"""Test the tools for voice assistants."""

from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant.common import MockConfigEntry, async_mock_service

from custom_components.deep_research.const import CONF_NOTIFY_DEVICES, CONF_SPEAK
from custom_components.deep_research.llm import async_get_tools
from custom_components.deep_research.manager import ResearchManager
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.llm import (
    LLM_API_ASSIST,
    LLMContext,
    ToolInput,
    ToolResult,
    async_get_api,
)
from homeassistant.setup import async_setup_component

from . import QUESTION, FakeModels, finish
from .test_manager import reload

START = "deep_research__StartResearch"
GET = "deep_research__GetResearch"
CANCEL = "deep_research__CancelResearch"


async def use(
    hass: HomeAssistant, tool: str, device_id: str | None = None, **arguments: Any
) -> ToolResult:
    """Use a tool as a language model does."""
    context = LLMContext(
        platform="test",
        context=Context(),
        language="en",
        assistant="conversation",
        device_id=device_id,
    )
    tools = async_get_tools(hass, context, LLM_API_ASSIST)
    assert tools is not None
    found = next(item for item in tools.tools if item.name == tool)
    data = found.parameters(arguments)
    return await found.async_call(hass, ToolInput(tool, data), context)


async def test_tools_are_offered(hass: HomeAssistant, manager: ResearchManager) -> None:
    """Test that the voice assistant gets the tools."""
    assert await async_setup_component(hass, "llm", {})
    context = LLMContext(
        platform="test",
        context=Context(),
        language="en",
        assistant="conversation",
        device_id=None,
    )
    api = await async_get_api(hass, LLM_API_ASSIST, context)
    assert {START, GET, CANCEL} <= {tool.name for tool in api.tools}
    assert async_get_tools(hass, context, "other") is None


async def test_not_loaded(
    hass: HomeAssistant, manager: ResearchManager, mock_config_entry: MockConfigEntry
) -> None:
    """Test that there are no tools while the integration is not loaded."""
    await hass.config_entries.async_unload(mock_config_entry.entry_id)
    context = LLMContext(
        platform="test", context=None, language=None, assistant=None, device_id=None
    )
    assert async_get_tools(hass, context, LLM_API_ASSIST) is None


async def test_conversation_continues_after_reload(
    hass: HomeAssistant, manager: ResearchManager, mock_config_entry: MockConfigEntry
) -> None:
    """Test that the tools kept by a conversation work after a reload."""
    context = LLMContext(
        platform="test",
        context=Context(),
        language="en",
        assistant="conversation",
        device_id=None,
    )
    offered = async_get_tools(hass, context, LLM_API_ASSIST)
    assert offered is not None
    start = next(tool for tool in offered.tools if tool.name == START)
    request = ToolInput(START, {"question": QUESTION, "details_confirmed": True})

    reloaded = await reload(hass, mock_config_entry)
    assert reloaded is not manager
    result = await start.async_call(hass, request, context)
    assert result.data["status"] == "started"
    await finish(hass)
    assert manager.records == {}
    assert len(reloaded.completed) == 1

    await hass.config_entries.async_unload(mock_config_entry.entry_id)
    with pytest.raises(HomeAssistantError) as error:
        await start.async_call(hass, request, context)
    assert error.value.translation_key == "not_loaded"


async def test_start(
    hass: HomeAssistant, manager: ResearchManager, satellite_device: str
) -> None:
    """Test starting a research by voice."""
    calls = async_mock_service(hass, "assist_satellite", "start_conversation")
    result = await use(
        hass, START, satellite_device, question=QUESTION, depth="standard"
    )
    assert result.data == {
        "status": "started",
        "researches_before_this_one": 0,
        "delivery": "The result will be spoken here when it is ready.",
    }
    await finish(hass)
    assert len(calls) == 1
    assert manager.completed[0].depth == "standard"


async def test_questions(
    hass: HomeAssistant, manager: ResearchManager, models: FakeModels
) -> None:
    """Test that missing details are asked for once."""
    models.answers["clarify"] = {"ready": False, "questions": ["How much?"]}
    result = await use(hass, START, question=QUESTION)
    assert result.data == {"status": "needs_details", "questions": ["How much?"]}
    assert manager.active == []
    result = await use(hass, START, question=QUESTION, details_confirmed=True)
    assert result.data["status"] == "started"
    assert "in a few minutes" in result.data["delivery"]
    await finish(hass)


async def test_delivery_to_the_phone(
    hass: HomeAssistant,
    manager: ResearchManager,
    mock_config_entry: MockConfigEntry,
    satellite_device: str,
) -> None:
    """Test a home that wants the reports only on the phone."""
    await reload(
        hass, mock_config_entry, **{CONF_SPEAK: "off", CONF_NOTIFY_DEVICES: ["phone"]}
    )
    with patch(
        "custom_components.deep_research.manager.async_notify", return_value=True
    ) as notify:
        result = await use(hass, START, satellite_device, question=QUESTION)
        assert result.data["delivery"] == "The whole report will be sent to the phone."
        await finish(hass)
        result = await use(hass, GET, send_to_phone=True)
    assert result.data["sent_to_phone"] is True
    assert notify.await_count == 2


async def test_failed_start(hass: HomeAssistant, manager: ResearchManager) -> None:
    """Test that the model learns why a research did not start."""
    with patch.object(
        manager, "async_start", side_effect=HomeAssistantError("Too many")
    ):
        result = await use(hass, START, question=QUESTION)
    assert result.error
    assert result.data == {"error": "Too many"}


async def test_get(
    hass: HomeAssistant, manager: ResearchManager, models: FakeModels
) -> None:
    """Test asking for the state and the result."""
    result = await use(hass, GET)
    assert result.data == {"running": [], "progress_percent": 0, "reports": []}

    record = await manager.async_start(QUESTION)
    result = await use(hass, GET)
    assert result.data["running"] == [{"question": QUESTION, "status": "running"}]
    await finish(hass)
    result = await use(hass, GET, subject="dishwasher")
    assert result.data["report"]["id"] == record.id
    assert result.data["report"]["text"].startswith("# The quietest dishwasher")
    assert result.data["reports"] == ["The quietest dishwasher"]
    assert "report" not in (await use(hass, GET, subject="bicycles")).data


async def test_get_failed(
    hass: HomeAssistant, manager: ResearchManager, models: FakeModels
) -> None:
    """Test asking for the result of a research that failed."""
    models.answers["plan"] = HomeAssistantError("overloaded")
    await manager.async_start(QUESTION)
    await finish(hass)
    result = await use(hass, GET)
    assert result.data["last_research"]["error"] == "model_failed"


async def test_cancel(hass: HomeAssistant, manager: ResearchManager) -> None:
    """Test cancelling by voice."""
    await manager.async_start(QUESTION)
    assert (await use(hass, CANCEL)).data == {"cancelled": [QUESTION]}
    assert (await use(hass, CANCEL)).data == {"cancelled": []}


@pytest.mark.parametrize("depth", ["endless", 3])
async def test_invalid_depth(
    hass: HomeAssistant, manager: ResearchManager, depth: Any
) -> None:
    """Test a depth that does not exist."""
    with pytest.raises(Exception, match="depth"):
        await use(hass, START, question=QUESTION, depth=depth)
