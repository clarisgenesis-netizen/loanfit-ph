"""Talks to the language model. No UI code lives here."""
import json
import logging
import time

from dotenv import load_dotenv
from openai import OpenAI, OpenAIError
from pydantic import BaseModel, ValidationError

from config import EMBEDDING_MODEL, MAX_OUTPUT_TOKENS, MODEL_NAME, REASONING_EFFORT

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


def ask(question: str) -> str:
    """Send one question to the model and return its answer text."""
    start = time.perf_counter()
    status = "ok"
    usage = None
    try:
        response = _get_client().responses.create(
            model=MODEL_NAME,
            reasoning={"effort": REASONING_EFFORT},
            input=question,
            max_output_tokens=500,
        )
        usage = response.usage
        return response.output_text
    except OpenAIError:
        status = "error"
        raise
    finally:
        latency_ms = round((time.perf_counter() - start) * 1000)
        logger.info(json.dumps({
            "event": "llm_call",
            "model": MODEL_NAME,
            "status": status,
            "latency_ms": latency_ms,
            "input_tokens": usage.input_tokens if usage else None,
            "output_tokens": usage.output_tokens if usage else None,
        }))


def ask_structured[Shape: BaseModel](instructions: str, content: str, shape: type[Shape]) -> Shape:
    """Ask the model to fill in a fixed form, and return the completed form."""
    start = time.perf_counter()
    status = "error"
    usage = None
    try:
        response = _get_client().responses.parse(
            model=MODEL_NAME,
            reasoning={"effort": REASONING_EFFORT},
            instructions=instructions,
            input=content,
            text_format=shape,
            max_output_tokens=MAX_OUTPUT_TOKENS,
        )
        usage = response.usage
        if response.output_parsed is None:  # refused, or cut off
            raise ModelAnswerError("The model returned no usable answer.")
        status = "ok"
        return response.output_parsed
    except ValidationError as error:
        raise ModelAnswerError("The model's answer did not match the form.") from error
    finally:
        logger.info(json.dumps({
            "event": "structured_llm_call",
            "model": MODEL_NAME,
            "status": status,
            "latency_ms": round((time.perf_counter() - start) * 1000),
            "input_tokens": usage.input_tokens if usage else None,
            "output_tokens": usage.output_tokens if usage else None,
        }))


def embed(texts: list[str]) -> list[list[float]]:
    """Turn texts into lists of numbers that represent their meaning."""
    start = time.perf_counter()
    status = "ok"
    usage = None
    try:
        response = _get_client().embeddings.create(model=EMBEDDING_MODEL, input=texts)
        usage = response.usage
        return [item.embedding for item in response.data]
    except OpenAIError:
        status = "error"
        raise
    finally:
        logger.info(json.dumps({
            "event": "embedding_call",
            "model": EMBEDDING_MODEL,
            "status": status,
            "latency_ms": round((time.perf_counter() - start) * 1000),
            "texts": len(texts),
            "input_tokens": usage.prompt_tokens if usage else None,
        }))
