"""Thin Gemini client wrapper (lazy singleton) with transient-error retries."""
from __future__ import annotations

import logging
import time
from functools import lru_cache

from google import genai
from google.genai import errors

from app.config import GEMINI_API_KEY, GEMINI_MODEL

MODEL = GEMINI_MODEL

# We drive function calling manually (for the tool trace + a separate structured
# final call), so the SDK logs a benign notice that automatic function calling is
# disabled. Filter just that one message to keep logs clean.
logging.getLogger().addFilter(
    lambda rec: "automatic_function_calling" not in rec.getMessage()
)

# Gemini status codes worth retrying: rate limit, and transient server errors.
_RETRY_CODES = {429, 500, 502, 503, 504}


class MissingAPIKey(RuntimeError):
    pass


@lru_cache(maxsize=1)
def get_client() -> genai.Client:
    if not GEMINI_API_KEY:
        raise MissingAPIKey(
            "GEMINI_API_KEY is not set. Copy .env.example to .env and add your key "
            "(get one at https://aistudio.google.com/apikey)."
        )
    return genai.Client(api_key=GEMINI_API_KEY)


def generate(contents, config, retries: int = 4):
    """generate_content with exponential backoff on transient Gemini errors
    (e.g. 503 'high demand'), so a demand spike doesn't break the demo."""
    client = get_client()
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            return client.models.generate_content(
                model=MODEL, contents=contents, config=config
            )
        except errors.APIError as exc:
            if getattr(exc, "code", None) in _RETRY_CODES and attempt < retries - 1:
                last_exc = exc
                time.sleep(2.0 * (attempt + 1))
                continue
            raise
    raise last_exc  # type: ignore[misc]
