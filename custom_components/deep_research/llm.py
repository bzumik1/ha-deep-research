"""Tools of the Deep Research integration for voice assistants."""

from typing import Any, override

import probatio

from homeassistant.components.llm import LLMTools
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.llm import (
    LLM_API_ASSIST,
    LLMContext,
    Tool,
    ToolAnnotations,
    ToolInput,
    ToolResult,
)

from . import DeepResearchConfigEntry
from .const import DOMAIN, Depth
from .delivery import satellite_of_device
from .manager import ResearchManager

MAX_REPORT_LENGTH = 16000
MAX_TITLES = 10


class ResearchTool(Tool):
    """A tool that works with the researches."""

    integration = DOMAIN

    def __init__(self, manager: ResearchManager) -> None:
        """Initialize the tool."""
        self._manager = manager


class StartResearchTool(ResearchTool):
    """Tool for starting a research."""

    name = f"{DOMAIN}__StartResearch"
    title = "Start an in-depth research"
    description = (
        "Starts an in-depth web research that reads many pages, compares them, checks "
        "the facts and takes several minutes. It continues after this conversation. Use "
        "it when the user asks to research, analyze, compare or find out something "
        "thoroughly, and for questions that need several sources and careful judgement, "
        "such as what to buy or whether something is worth it. Do not use it for simple "
        "facts, the weather, news headlines or the control of the home. If the status is "
        "needs_details, ask the user the returned questions and then call the tool again "
        "with the answers added to the question and details_confirmed set to true. If "
        "the status is started, say in one short sentence that you are looking into it "
        "and how the user gets the result. Do not answer the question yourself."
    )
    annotations = ToolAnnotations(read_only=False, destructive=False)
    parameters = probatio.Schema(
        {
            probatio.Required(
                "question",
                description=(
                    "The complete question in the language of the user. The research "
                    "does not know this conversation, so include every detail that the "
                    "user mentioned in it, such as the budget, the size and the "
                    "preferences. The question is sent to the internet. Never add "
                    "anything that the user did not say: no wishes of your own, no town "
                    "or address, and no names of people, rooms or devices from the home."
                ),
            ): str,
            probatio.Optional(
                "depth",
                description=(
                    "Set it only when the user says how thorough the research should "
                    "be: quick, standard or deep."
                ),
            ): probatio.In([depth.value for depth in Depth]),
            probatio.Optional(
                "details_confirmed",
                description=(
                    "Set it to true when the user has answered the questions or does "
                    "not want to answer them."
                ),
            ): bool,
        }
    )

    @override
    async def async_call(
        self, hass: HomeAssistant, tool_input: ToolInput, llm_context: LLMContext
    ) -> ToolResult:
        """Start a research or ask for the missing details."""
        arguments = tool_input.tool_args
        question: str = arguments["question"]
        manager = self._manager
        if manager.asks_for_details and not arguments.get("details_confirmed"):
            questions = await manager.async_clarify(question)
            if questions:
                return ToolResult(
                    data={"status": "needs_details", "questions": [*questions]}
                )
        satellite = satellite_of_device(hass, llm_context.device_id)
        depth = arguments.get("depth")
        waiting = len(manager.active)
        try:
            await manager.async_start(
                question, Depth(depth) if depth else None, satellite
            )
        except HomeAssistantError as err:
            return ToolResult(data={"error": str(err)}, error=True)
        delivery = []
        if satellite and manager.speaks:
            delivery.append("The result will be spoken here when it is ready.")
        if manager.phones:
            delivery.append("The whole report will be sent to the phone.")
        if not delivery:
            delivery.append("The user can ask for the result in a few minutes.")
        return ToolResult(
            data={
                "status": "started",
                "researches_before_this_one": waiting,
                "delivery": " ".join(delivery),
            }
        )


class GetResearchTool(ResearchTool):
    """Tool for reading the state and the results of the researches."""

    name = f"{DOMAIN}__GetResearch"
    title = "Get the result of a research"
    description = (
        "Returns how the running in-depth research goes and the report of an earlier "
        "one. Use it when the user asks how the research is going, what came out of it, "
        "or for details from a report. Answer briefly from the report. It can also send "
        "the report to the phone again."
    )
    annotations = ToolAnnotations(read_only=False, destructive=False)
    parameters = probatio.Schema(
        {
            probatio.Optional(
                "subject",
                description=(
                    "What the research was about, in a few words. Omit it for the "
                    "newest report."
                ),
            ): str,
            probatio.Optional(
                "send_to_phone",
                description="Set it to true when the user wants the report on the phone.",
            ): bool,
        }
    )

    @override
    async def async_call(
        self, hass: HomeAssistant, tool_input: ToolInput, llm_context: LLMContext
    ) -> ToolResult:
        """Return the state and the best matching report."""
        manager = self._manager
        data: dict[str, Any] = {
            "running": [
                {"question": record.question, "status": record.status.value}
                for record in manager.active
            ],
            "progress_percent": manager.progress,
            "reports": [record.title for record in manager.completed[:MAX_TITLES]],
        }
        if record := manager.find(tool_input.tool_args.get("subject")):
            data["report"] = {
                **record.summary(),
                "text": (record.report.as_markdown() if record.report else "")[
                    :MAX_REPORT_LENGTH
                ],
            }
            if tool_input.tool_args.get("send_to_phone"):
                data["sent_to_phone"] = await manager.async_send_to_phones(record)
        elif not manager.active and (failed := next(reversed(manager.records), None)):
            data["last_research"] = manager.records[failed].summary()
        return ToolResult(data=data)


class CancelResearchTool(ResearchTool):
    """Tool for cancelling the researches."""

    name = f"{DOMAIN}__CancelResearch"
    title = "Cancel the research"
    description = (
        "Cancels the running in-depth research and those that wait for it. Use it only "
        "when the user asks to stop the research."
    )
    annotations = ToolAnnotations(read_only=False, destructive=True, open_world=False)

    @override
    async def async_call(
        self, hass: HomeAssistant, tool_input: ToolInput, llm_context: LLMContext
    ) -> ToolResult:
        """Cancel everything."""
        cancelled = await self._manager.async_cancel()
        return ToolResult(data={"cancelled": [record.question for record in cancelled]})


@callback
def async_get_tools(
    hass: HomeAssistant, llm_context: LLMContext, api_id: str
) -> LLMTools | None:
    """Return the tools for the Assist API."""
    entries: list[DeepResearchConfigEntry] = hass.config_entries.async_loaded_entries(
        DOMAIN
    )
    if api_id != LLM_API_ASSIST or not entries:
        return None
    manager = entries[0].runtime_data
    return LLMTools(
        tools=[
            StartResearchTool(manager),
            GetResearchTool(manager),
            CancelResearchTool(manager),
        ]
    )
