"""Sends step timings and results to Logfire. Without a LOGFIRE_TOKEN, nothing is sent.

By default a trace holds step names, bank names, categories, status, time and token counts.
It never holds the borrower's figures, the bank's words or the model's text.
TRACE_CONTENT=true adds model inputs and outputs. Use it only with synthetic test data.
"""
import os
from collections.abc import Callable
from contextlib import contextmanager
from functools import wraps

# Offline checks never call setup_tracing(), so Logfire should stay quiet there.
os.environ.setdefault("LOGFIRE_IGNORE_NO_CONFIG", "1")

import logfire  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

CONTENT_FIELDS = ("model_input", "model_output")


def _keep_test_content(match: logfire.ScrubMatch):
    """Logfire hides text such as "authorization letters". Keep it in our test content only."""
    return match.value if set(match.path) & set(CONTENT_FIELDS) else None


def setup_tracing() -> None:
    """Call once, when the app or a live script starts."""
    load_dotenv()
    logfire.configure(
        service_name="loanfit-ph",
        environment=os.getenv("APP_ENV") or "local",
        send_to_logfire="if-token-present",
        console=False,
        scrubbing=logfire.ScrubbingOptions(callback=_keep_test_content),
    )


@contextmanager
def span(name: str):
    """Time one piece of work. On failure, record the error type but not its message."""
    failure = None
    with logfire.span(name) as current:
        try:
            yield current
        except Exception as error:
            failure = error
            current.set_attribute("error_type", type(error).__name__)
            current.set_level("error")
    if failure:
        raise failure  # raised outside the span, so Logfire never copies the message


def traced(name: str) -> Callable:
    """Put a whole function inside one span, so its steps appear under it."""
    def decorate(function: Callable) -> Callable:
        @wraps(function)
        def wrapper(*args, **kwargs):
            with span(name):
                return function(*args, **kwargs)
        return wrapper
    return decorate


def add_test_content(current, model_input: str, model_output: str) -> None:
    """Attach the model's text only when TRACE_CONTENT is switched on."""
    if os.getenv("TRACE_CONTENT", "").lower() == "true":
        current.set_attribute("model_input", model_input)
        current.set_attribute("model_output", model_output)
