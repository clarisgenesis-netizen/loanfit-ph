"""Talks to the language model. No UI code lives here."""
import json
import logging
import time

from dotenv import load_dotenv
from openai import OpenAI, OpenAIError

from config import MODEL_NAME, REASONING_EFFORT

load_dotenv()

logger = logging.getLogger("loanfit.llm")

_client = None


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