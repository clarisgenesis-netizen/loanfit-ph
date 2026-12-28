"""One-off check: can our key reach the configured model?"""
import os
import time

from dotenv import load_dotenv
from openai import OpenAI

from config import MODEL_NAME, REASONING_EFFORT

load_dotenv()  # reads .env into environment variables

if not os.getenv("OPENAI_API_KEY"):
    raise SystemExit("OPENAI_API_KEY is missing. Check your .env file.")

client = OpenAI()  # picks up OPENAI_API_KEY automatically

start = time.perf_counter()
response = client.responses.create(
    model=MODEL_NAME,
    reasoning={"effort": REASONING_EFFORT},
    input="Reply with exactly: Model check OK",
    max_output_tokens=50,
)
latency_ms = (time.perf_counter() - start) * 1000

print("Model:", response.model)
print("Answer:", response.output_text)
print(f"Latency: {latency_ms:.0f} ms")
print("Tokens in/out:", response.usage.input_tokens, "/", response.usage.output_tokens)