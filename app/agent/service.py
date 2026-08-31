import json
import logging
import os
from typing import Any, Protocol

from openai import AsyncOpenAI, OpenAIError

from app.agent.prompt import SYSTEM_PROMPT
from app.agent.tools import TOOL_SCHEMAS, AirportToolLayer
from app.models import ChatMessage, ChatResponse


logger = logging.getLogger(__name__)
DEFAULT_MODEL = "gpt-5.6"
MAX_TOOL_ROUNDS = 3


class AgentConfigurationError(RuntimeError):
    pass


class AgentServiceError(RuntimeError):
    pass


class ResponsesClient(Protocol):
    responses: Any


class ChatAgentService:
    def __init__(
        self,
        client: ResponsesClient,
        tools: AirportToolLayer,
        *,
        model: str = DEFAULT_MODEL,
        max_tool_rounds: int = MAX_TOOL_ROUNDS,
    ) -> None:
        self._client = client
        self._tools = tools
        self._model = model
        self._max_tool_rounds = max_tool_rounds

    @classmethod
    def from_environment(cls, tools: AirportToolLayer) -> "ChatAgentService":
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise AgentConfigurationError("OPENAI_API_KEY is not configured")
        model = os.getenv("OPENAI_MODEL", DEFAULT_MODEL)
        return cls(AsyncOpenAI(api_key=api_key), tools, model=model)

    async def chat(self, message: str, history: list[ChatMessage]) -> ChatResponse:
        input_items: list[Any] = [item.model_dump() for item in history]
        input_items.append({"role": "user", "content": message})
        tools_used: list[str] = []
        assumptions: list[str] = []

        try:
            for tool_round in range(self._max_tool_rounds + 1):
                response = await self._client.responses.create(
                    model=self._model,
                    instructions=SYSTEM_PROMPT,
                    input=input_items,
                    tools=TOOL_SCHEMAS,
                )
                calls = [item for item in response.output if item.type == "function_call"]
                if not calls:
                    answer = response.output_text.strip()
                    if not answer:
                        raise AgentServiceError("The model returned no answer")
                    return ChatResponse(
                        answer=answer,
                        tools_used=tools_used,
                        assumptions=list(dict.fromkeys(assumptions)),
                    )

                if tool_round >= self._max_tool_rounds:
                    break
                input_items.extend(response.output)
                for call in calls:
                    execution = await self._tools.execute(call.name, call.arguments)
                    tools_used.append(call.name)
                    assumptions.extend(execution.assumptions)
                    input_items.append({
                        "type": "function_call_output",
                        "call_id": call.call_id,
                        "output": json.dumps(execution.result),
                    })
            return ChatResponse(
                answer="I could not complete the request within the tool-call limit. Please narrow the question.",
                tools_used=tools_used,
                assumptions=list(dict.fromkeys(assumptions)),
            )
        except OpenAIError as exc:
            logger.warning("OpenAI request failed: %s", type(exc).__name__)
            raise AgentServiceError("The conversational analysis service is unavailable") from exc
        except AgentServiceError:
            raise
        except Exception as exc:
            logger.exception("Unexpected conversational analysis failure")
            raise AgentServiceError("The conversational analysis service is unavailable") from exc
