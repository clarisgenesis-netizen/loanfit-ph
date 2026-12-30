"""Talks to the language model. No UI code lives here."""
import json
import logging
import time
from contextlib import contextmanager
from dataclasses import dataclass

from dotenv import load_dotenv
from openai import OpenAI, OpenAIError
from pydantic import BaseModel, ValidationError

from config import EMBEDDING_MODEL, MAX_OUTPUT_TOKENS, MODEL_NAME, REASONING_EFFORT
from loanfit.tracing import add_test_content, span

load_dotenv()

logger = logging.getLogger("loanfit.llm")

_client = None


class ModelAnswerError(Exception):
    """The model replied, but not with a complete answer in the required shape."""


def _get_client() -> OpenAI:
    """Create the OpenAI client once, the first time it is needed."""
    global _client
    if _client is None:
        _client = OpenAI()
    return _client


@contextmanager
def _model_call(event: str, model: str):
    """Time one call, then write the same facts to the log and the trace. Never the text."""
    start = time.perf_counter()
    facts = {"event": event, "model": model, "status": "ok"}
    with span(event) as current:
        try:
            yield facts, current
        except Exception:
            facts["status"] = "error"
            raise
        finally:
            facts["latency_ms"] = round((time.perf_counter() - start) * 1000)
            logger.info(json.dumps(facts))
            for name, value in facts.items():
                current.set_attribute(name, value)


def ask(question: str) -> str:
    """Send one question to the model and return its answer text."""
    with _model_call("llm_call", MODEL_NAME) as (facts, _):
        response = _get_client().responses.create(
            model=MODEL_NAME,
            reasoning={"effort": REASONING_EFFORT},
            input=question,
            max_output_tokens=500,
        )
        facts["input_tokens"] = response.usage.input_tokens
        facts["output_tokens"] = response.usage.output_tokens
        return response.output_text


def ask_structured[Shape: BaseModel](instructions: str, content: str, shape: type[Shape]) -> Shape:
    """Ask the model to fill in a fixed form, and return the completed form."""
    with _model_call("structured_llm_call", MODEL_NAME) as (facts, current):
        try:
            response = _get_client().responses.parse(
                model=MODEL_NAME,
                reasoning={"effort": REASONING_EFFORT},
                instructions=instructions,
                input=content,
                text_format=shape,
                max_output_tokens=MAX_OUTPUT_TOKENS,
            )
        except ValidationError as error:
            raise ModelAnswerError("The model's answer did not match the form.") from error
        facts["input_tokens"] = response.usage.input_tokens
        facts["output_tokens"] = response.usage.output_tokens
        add_test_content(current, content, response.output_text)
        if response.output_parsed is None:  # refused, or cut off
            raise ModelAnswerError("The model returned no usable answer.")
        return response.output_parsed


@dataclass(frozen=True)
class ToolCall:
    """The model's request to run one of our functions."""
    call_id: str
    name: str
    arguments: str  # JSON text


@dataclass(frozen=True)
class ModelTurn[Shape: BaseModel]:
    """One reply: either tool requests, or the finished form."""
    tool_calls: list[ToolCall]
    answer: Shape | None


def ask_with_tools[Shape: BaseModel](
    instructions: str, messages: list[dict], tools: list[dict], shape: type[Shape]
) -> ModelTurn[Shape]:
    """Let the model choose a tool, or fill in the form when it is ready to answer."""
    with _model_call("tool_llm_call", MODEL_NAME) as (facts, current):
        try:
            response = _get_client().responses.parse(
                model=MODEL_NAME,
                reasoning={"effort": REASONING_EFFORT},
                instructions=instructions,
                input=messages,
                tools=tools,
                text_format=shape,
                max_output_tokens=MAX_OUTPUT_TOKENS,
            )
        except ValidationError as error:
            raise ModelAnswerError("The model's answer did not match the form.") from error
        facts["input_tokens"] = response.usage.input_tokens
        facts["output_tokens"] = response.usage.output_tokens
        calls = [ToolCall(item.call_id, item.name, item.arguments)
                 for item in response.output if item.type == "function_call"]
        facts["tools"] = ", ".join(call.name for call in calls) or "none"
        add_test_content(current, json.dumps(messages, ensure_ascii=False),
                         response.output_text or json.dumps([c.arguments for c in calls]))
        if not calls and response.output_parsed is None:
            raise ModelAnswerError("The model returned no usable answer.")
        return ModelTurn(calls, None if calls else response.output_parsed)


def embed(texts: list[str]) -> list[list[float]]:
    """Turn texts into lists of numbers that represent their meaning."""
    with _model_call("embedding_call", EMBEDDING_MODEL) as (facts, _):
        facts["texts"] = len(texts)
        response = _get_client().embeddings.create(model=EMBEDDING_MODEL, input=texts)
        facts["input_tokens"] = response.usage.prompt_tokens
        return [item.embedding for item in response.data]
