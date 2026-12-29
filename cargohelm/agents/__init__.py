from __future__ import annotations

import os

from google.adk.models.google_llm import Gemini
from google.genai import types


def build_model() -> Gemini:
    model_name = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    retry_options = types.HttpRetryOptions(
        attempts=6,
        initial_delay=2.0,
        max_delay=60.0,
        exp_base=2.0,
        jitter=0.5,
        http_status_codes=[429, 500, 503],
    )
    return Gemini(model=model_name, retry_options=retry_options)


def build_gen_config(temperature: float = 0.2, max_output_tokens: int = 2048) -> types.GenerateContentConfig:
    return types.GenerateContentConfig(
        temperature=temperature,
        max_output_tokens=max_output_tokens,
    )
