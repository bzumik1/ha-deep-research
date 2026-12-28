"""Test the management of the researches."""

import asyncio
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant.common import MockConfigEntry, async_mock_service
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.deep_research.const import (
    CONF_CLARIFY,
    CONF_MAX_MINUTES,
    CONF_MAX_SEARCHES,
    CONF_NOTIFY_DEVICES,
    CONF_PROGRESS_UPDATES,
    CONF_SPEAK,
    DOMAIN,
    Depth,
    Stage,
)
from custom_components.deep_research.manager import ResearchManager
from custom_components.deep_research.record import Status
from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from . import (
    QUESTION,
    READING_MODEL,
    SATELLITE,
    TEST_PAGE,
    FakeModels,
    finish,
    mock_searxng,
    setup_integration,
)


class Gate:
    """An answer that a model gives only when it is allowed to."""

    def __init__(self, answer: Any) -> None:
        """Initialize the gate."""
        self.answer = answer
        self.reached = asyncio.Event()
        self.open = asyncio.Event()

    async def __call__(self, _instructions: str) -> Any:
        """Wait and return the answer."""
        self.reached.set()
        await self.open.wait()
        return self.answer


@pytest.fixture
def gate(models: FakeModels) -> Gate:
    """Stop every research at its plan."""
    gate = Gate(models.answers["plan"])
    models.answers["plan"] = gate
    return gate


async def reload(
    hass: HomeAssistant, entry: MockConfigEntry, **options: Any
) -> ResearchManager:
    """Change the options and return the new manager."""
    hass.config_entries.async_update_entry(entry, options={**entry.options, **options})
    assert await hass.config_entries.async_reload(entry.entry_id)
    manager: ResearchManager = entry.runtime_data
    return manager


async def test_research(hass: HomeAssistant, manager: ResearchManager) -> None:
    """Test a research from the question to the stored report."""
    record = await manager.async_start(QUESTION)
    assert record.depth is Depth.QUICK
    assert manager.active == [record]
    assert record.title == QUESTION
    await finish(hass)
    assert record.status is Status.COMPLETED
    assert record.title == "The quietest dishwasher"
    assert manager.active == []
    assert manager.completed == [record]
    assert (manager.stage, manager.progress) == (Stage.IDLE, 0)


async def test_storage(
    hass: HomeAssistant,
    manager: ResearchManager,
    mock_config_entry: MockConfigEntry,
    satellite_device: str,
    gate: Gate,
) -> None:
    """Test that reports survive a restart and running researches do not."""
    async_mock_service(hass, "assist_satellite", "start_conversation")
    gate.open.set()
    finished = await manager.async_start(QUESTION, Depth.DEEP, SATELLITE)
    await finish(hass)
    gate.open.clear()
    gate.reached.clear()
    running = await manager.async_start("Another question")
    await gate.reached.wait()

    manager = await reload(hass, mock_config_entry)
    assert manager.records[finished.id] == finished
    assert manager.records[running.id].status is Status.INTERRUPTED
    assert manager.active == []


async def test_queue(hass: HomeAssistant, manager: ResearchManager, gate: Gate) -> None:
    """Test that only one research runs at a time."""
    records = [await manager.async_start(f"Question {number}") for number in range(5)]
    await gate.reached.wait()
    assert [record.status for record in records] == [
        Status.RUNNING,
        *[Status.QUEUED] * 4,
    ]
    with pytest.raises(ServiceValidationError) as error:
        await manager.async_start("One too many")
    assert error.value.translation_key == "queue_full"
    gate.open.set()
    await finish(hass)
    assert {record.status for record in records} == {Status.COMPLETED}


async def test_cancel(
    hass: HomeAssistant, manager: ResearchManager, gate: Gate
) -> None:
    """Test cancelling one research and all of them."""
    records = [await manager.async_start(f"Question {number}") for number in range(3)]
    await gate.reached.wait()
    assert await manager.async_cancel(records[1].id) == [records[1]]
    assert records[0].status is Status.RUNNING
    assert await manager.async_cancel() == [records[0], records[2]]
    await finish(hass)
    assert {record.status for record in records} == {Status.CANCELLED}
    assert manager.stage is Stage.IDLE
    assert await manager.async_cancel() == []


async def test_delete(
    hass: HomeAssistant, manager: ResearchManager, gate: Gate
) -> None:
    """Test deleting a running research and an unknown one."""
    record = await manager.async_start(QUESTION)
    await gate.reached.wait()
    await manager.async_delete(record.id)
    await finish(hass)
    assert manager.records == {}
    with pytest.raises(ServiceValidationError) as error:
        await manager.async_delete(record.id)
    assert error.value.translation_key == "report_not_found"


async def test_number_of_stored_researches(
    hass: HomeAssistant, manager: ResearchManager
) -> None:
    """Test that the oldest researches are deleted."""
    with patch("custom_components.deep_research.manager.MAX_RECORDS", 2):
        for number in range(4):
            await manager.async_start(f"Question {number}")
            await finish(hass)
    assert [record.question for record in manager.records.values()] == [
        "Question 2",
        "Question 3",
    ]


async def test_find(
    hass: HomeAssistant, manager: ResearchManager, models: FakeModels
) -> None:
    """Test finding a report by its subject."""
    assert manager.find() is None
    assert manager.find("dishwasher") is None
    dishwasher = await manager.async_start(QUESTION)
    await finish(hass)
    models.answers["plan"] = models.answers["plan"] | {"title": "Tepelná čerpadla"}
    pump = await manager.async_start("Jaké tepelné čerpadlo?")
    await finish(hass)
    assert manager.find() is pump
    assert manager.find("quiet dishwashers") is dishwasher
    assert manager.find("tepelným čerpadlem") is pump
    assert manager.find("bicycles") is None


@pytest.mark.parametrize(
    ("answer", "questions"),
    [
        ({"ready": True, "questions": ["Ignored?"]}, []),
        (
            {"ready": False, "questions": ["How much?", "How big?", "x"]},
            ["How much?", "How big?"],
        ),
        (HomeAssistantError("overloaded"), []),
    ],
)
async def test_questions_before_the_research(
    manager: ResearchManager, models: FakeModels, answer: Any, questions: list[str]
) -> None:
    """Test asking for missing details."""
    models.answers["clarify"] = answer
    assert await manager.async_clarify(QUESTION) == questions
    assert models.calls[0].entity_id == READING_MODEL


async def test_slow_questions(manager: ResearchManager, models: FakeModels) -> None:
    """Test that nobody waits for the questions for long."""
    models.answers["clarify"] = Gate({})
    with patch("custom_components.deep_research.manager.CLARIFY_TIMEOUT", 0):
        assert await manager.async_clarify(QUESTION) == []


async def test_failure(
    hass: HomeAssistant,
    manager: ResearchManager,
    models: FakeModels,
    satellite_device: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that a failure is spoken in the language of the home."""
    await hass.config.async_update(language="cs")
    calls = async_mock_service(hass, "assist_satellite", "announce")
    models.answers["read"] = {"kind": "other", "findings": []}
    record = await manager.async_start(QUESTION, satellite=SATELLITE)
    await finish(hass)
    assert record.status is Status.FAILED
    assert record.error == "nothing_found"
    assert record.summary()["error"] == "nothing_found"
    assert (
        calls[0].data["message"] == "Na webu jsem nenašel žádné použitelné informace."
    )
    assert f"The research {record.id} failed" in caplog.text


async def test_unexpected_failure(
    hass: HomeAssistant,
    manager: ResearchManager,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that a bug does not stop the next research."""
    with patch(
        "custom_components.deep_research.manager.Researcher.async_run",
        side_effect=RuntimeError("bug"),
    ):
        record = await manager.async_start(QUESTION)
        await finish(hass)
    assert record.error == "unexpected"
    assert "failed unexpectedly" in caplog.text
    caplog.clear()
    record = await manager.async_start(QUESTION)
    await finish(hass)
    assert record.status is Status.COMPLETED


async def test_rejected_key(
    hass: HomeAssistant,
    models: FakeModels,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Test that a new key is asked for when the old one stops working."""
    aioclient_mock.get("https://api.tavily.com/usage", json={})
    aioclient_mock.post("https://api.tavily.com/search", status=401)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"provider": "tavily", "api_key": "old"},
        options={"research_model": "ai_task.research"},
    )
    manager = await setup_integration(hass, entry)
    record = await manager.async_start(QUESTION, Depth.QUICK)
    await finish(hass)
    assert record.error == "search_auth"
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert flows[0]["context"]["source"] == SOURCE_REAUTH


async def test_result_by_voice(
    hass: HomeAssistant, manager: ResearchManager, satellite_device: str
) -> None:
    """Test that the voice assistant that was asked says the result."""
    calls = async_mock_service(hass, "assist_satellite", "start_conversation")
    await manager.async_start(QUESTION, satellite=SATELLITE)
    await finish(hass)
    assert calls[0].data["start_message"] == "Buy the Bosch, it is the quietest one."


async def test_silence(
    hass: HomeAssistant,
    manager: ResearchManager,
    mock_config_entry: MockConfigEntry,
    satellite_device: str,
) -> None:
    """Test that nothing is spoken when it is turned off."""
    manager = await reload(hass, mock_config_entry, **{CONF_SPEAK: "off"})
    calls = [
        async_mock_service(hass, "assist_satellite", action)
        for action in ("announce", "start_conversation")
    ]
    with patch("custom_components.deep_research.manager.UPDATE_INTERVALS", (0,)):
        record = await manager.async_start(QUESTION, satellite=SATELLITE)
        await finish(hass)
    assert record.status is Status.COMPLETED
    assert calls == [[], []]


@pytest.mark.parametrize(("enabled", "spoken"), [(True, True), (False, False)])
async def test_updates(
    hass: HomeAssistant,
    manager: ResearchManager,
    models: FakeModels,
    mock_config_entry: MockConfigEntry,
    satellite_device: str,
    enabled: bool,
    spoken: bool,
) -> None:
    """Test that the voice assistant says how the research goes."""
    manager = await reload(hass, mock_config_entry, **{CONF_PROGRESS_UPDATES: enabled})
    async_mock_service(hass, "assist_satellite", "start_conversation")
    calls = async_mock_service(hass, "assist_satellite", "announce")
    gate = Gate(models.answers["section"])
    models.answers["section"] = gate
    models.answers["update"] = (
        *[HomeAssistantError("overloaded")] * 4,
        "I have found a dishwasher with 42 decibels.",
    )
    with patch("custom_components.deep_research.manager.UPDATE_INTERVALS", (0.001,)):
        record = await manager.async_start(QUESTION, satellite=SATELLITE)
        await gate.reached.wait()
        await asyncio.sleep(0.1)
        gate.open.set()
        await finish(hass)
    assert record.status is Status.COMPLETED
    assert bool(calls) is spoken
    if spoken:
        assert calls[0].data["message"] == "I have found a dishwasher with 42 decibels."


async def test_phones(
    hass: HomeAssistant,
    manager: ResearchManager,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test that the report is sent to the phones."""
    record = await manager.async_start(QUESTION)
    assert not await manager.async_send_to_phones(record)
    await finish(hass)
    manager = await reload(hass, mock_config_entry, **{CONF_NOTIFY_DEVICES: ["phone"]})
    with patch(
        "custom_components.deep_research.manager.async_notify", return_value=True
    ) as notify:
        record = await manager.async_start(QUESTION)
        await finish(hass)
    notify.assert_awaited_once_with(
        hass,
        ["phone"],
        "The quietest dishwasher",
        "Buy the Bosch, it is the quietest one.",
        f"https://home.example{record.path}",
    )


async def test_options(
    hass: HomeAssistant,
    manager: ResearchManager,
    models: FakeModels,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test the limits and the default model for reading."""
    options = {
        key: value
        for key, value in mock_config_entry.options.items()
        if key != "reading_model"
    }
    hass.config_entries.async_update_entry(mock_config_entry, options=options)
    manager = await reload(
        hass,
        mock_config_entry,
        **{CONF_MAX_SEARCHES: 1.0, CONF_MAX_MINUTES: 5.0, CONF_CLARIFY: False},
    )
    assert not manager.asks_for_details
    aioclient_mock.clear_requests()
    mock_searxng(aioclient_mock)
    aioclient_mock.get(TEST_PAGE, status=404)
    await manager.async_start(QUESTION)
    await finish(hass)
    searches = [call for call in aioclient_mock.mock_calls if "/search" in str(call[1])]
    assert len(searches) == 1
    assert {call.entity_id for call in models.calls} == {"ai_task.research"}
