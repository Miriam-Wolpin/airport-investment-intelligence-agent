import asyncio
import copy
import json
from types import SimpleNamespace
from typing import Any

from app.agent.prompt import OUT_OF_SCOPE_RESPONSE, SYSTEM_PROMPT
from app.agent.service import ChatAgentService
from app.agent.tools import AirportToolLayer, ToolExecution
from app.models import Airport, ChatMessage
from app.services.analysis_service import AnalysisService
from app.services.metrics_service import MetricsService


class FakeResponses:
    def __init__(self, responses: list[Any]) -> None:
        self._responses = iter(responses)
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(copy.deepcopy(kwargs))
        return next(self._responses)


class FakeClient:
    def __init__(self, responses: list[Any]) -> None:
        self.responses = FakeResponses(responses)


class RecordingTools:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def execute(self, name: str, arguments: str) -> ToolExecution:
        self.calls.append((name, arguments))
        return ToolExecution({"expansion_opportunity_score": 73}, ["screening score"])


def function_response() -> Any:
    call = SimpleNamespace(
        type="function_call",
        name="analyze_airport",
        arguments='{"iata_code":"SFO"}',
        call_id="call-1",
    )
    return SimpleNamespace(output=[call], output_text="")


def text_response(answer: str = "SFO scores 73.") -> Any:
    return SimpleNamespace(output=[], output_text=answer)


def test_tool_result_is_returned_to_model_and_service_is_invoked() -> None:
    client = FakeClient([function_response(), text_response()])
    tools = RecordingTools()
    service = ChatAgentService(client, tools)  # type: ignore[arg-type]

    result = asyncio.run(service.chat("Analyze SFO", []))

    assert tools.calls == [("analyze_airport", '{"iata_code":"SFO"}')]
    second_input = client.responses.calls[1]["input"]
    output = next(item for item in second_input if isinstance(item, dict) and item.get("type") == "function_call_output")
    assert json.loads(output["output"])["expansion_opportunity_score"] == 73
    assert result.tools_used == ["analyze_airport"]


def test_unrelated_question_receives_scoped_response() -> None:
    client = FakeClient([text_response(OUT_OF_SCOPE_RESPONSE)])
    tools = RecordingTools()
    service = ChatAgentService(client, tools)  # type: ignore[arg-type]

    result = asyncio.run(service.chat("Tell me about Trump", []))

    assert result.answer == OUT_OF_SCOPE_RESPONSE
    assert "Trump" not in result.answer
    assert result.tools_used == []
    assert client.responses.calls[0]["instructions"] == SYSTEM_PROMPT


def test_airport_follow_up_preserves_prior_context_and_uses_tool() -> None:
    client = FakeClient([function_response(), text_response("SFO remains more congested.")])
    tools = RecordingTools()
    service = ChatAgentService(client, tools)  # type: ignore[arg-type]
    history = [
        ChatMessage(role="user", content="Analyze SFO"),
        ChatMessage(role="assistant", content="SFO has a complete screening score."),
    ]

    result = asyncio.run(
        service.chat("How does its congestion compare with the national universe?", history)
    )

    first_input = client.responses.calls[0]["input"]
    assert first_input[:2] == [item.model_dump() for item in history]
    assert first_input[-1] == {
        "role": "user",
        "content": "How does its congestion compare with the national universe?",
    }
    assert tools.calls == [("analyze_airport", '{"iata_code":"SFO"}')]
    assert result.answer == "SFO remains more congested."


def test_invalid_tool_arguments_return_safe_error() -> None:
    layer = AirportToolLayer(None, None, None, None)  # type: ignore[arg-type]
    result = asyncio.run(layer.execute("analyze_airport", '{"iata_code":"SFO; DROP"}'))

    assert "error" in result.result
    assert "Invalid tool arguments" in result.result["error"]


def test_tool_round_limit_is_enforced() -> None:
    client = FakeClient([function_response(), function_response(), function_response()])
    tools = RecordingTools()
    service = ChatAgentService(client, tools, max_tool_rounds=2)  # type: ignore[arg-type]

    result = asyncio.run(service.chat("Keep calling tools", []))

    assert len(tools.calls) == 2
    assert len(client.responses.calls) == 3
    assert "tool-call limit" in result.answer


class StubAirportService:
    def __init__(self, airport: Airport) -> None:
        self.airport = airport

    async def get_airport(self, iata_code: str) -> Airport | None:
        return self.airport if iata_code == self.airport.iata_code else None


def test_analysis_wrapper_preserves_deterministic_score() -> None:
    sfo = Airport(
        iata_code="SFO",
        name="San Francisco International Airport",
        airport_type="large_airport",
        municipality="San Francisco",
        region_code="US-CA",
        country_code="US",
        latitude=37.619,
        longitude=-122.375,
    )
    analysis_service = AnalysisService()
    layer = AirportToolLayer(
        StubAirportService(sfo),  # type: ignore[arg-type]
        MetricsService(),
        analysis_service,
        None,  # type: ignore[arg-type]
    )

    result = asyncio.run(layer.execute("analyze_airport", '{"iata_code":"SFO"}'))

    expected = analysis_service.get_artifact().airports["SFO"].expansion_opportunity_score
    assert result.result["expansion_opportunity_score"] == expected
