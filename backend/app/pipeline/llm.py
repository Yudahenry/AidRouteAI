"""OpenRouter client (OpenAI-compatible): primary model -> fallback model -> one JSON repair -> LLMUnavailable.

Model names come only from env (OPENROUTER_MODEL, OPENROUTER_FALLBACK_MODEL). The API key is never logged.
"""
import json
import logging
import time

import httpx
from pydantic import BaseModel, ValidationError

from ..config import get_settings

log = logging.getLogger("aidroute.llm")

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
TIMEOUT_S = 12.0
SKIP_S = 60.0  # a model that answered 401/402/403 is skipped this long: retrying cannot succeed sooner
_skip_until: dict[str, float] = {}
MAX_TOKENS = 1024  # caps the cost OpenRouter reserves per call: without it a low balance gets 402 on every call
_transport: httpx.BaseTransport | None = None  # tests swap in httpx.MockTransport


class LLMUnavailable(Exception):
    def __init__(self, message: str, attempts: list[dict] | None = None):
        super().__init__(message)
        self.attempts = attempts or []


def _post(model: str, payload: dict) -> dict:
    s = get_settings()
    with httpx.Client(timeout=TIMEOUT_S, transport=_transport) as client:
        resp = client.post(OPENROUTER_URL, headers={"Authorization": f"Bearer {s.openrouter_api_key}"},
                           json={"max_tokens": MAX_TOKENS, **payload, "model": model})
        resp.raise_for_status()
        return resp.json()


def complete(payload: dict) -> tuple[dict, dict]:
    """Try primary then fallback model. Returns (response_json, meta). Raises LLMUnavailable."""
    s = get_settings()
    if not s.llm_configured:
        raise LLMUnavailable("LLM not configured")
    attempts: list[dict] = []
    for model in filter(None, dict.fromkeys([s.openrouter_model, s.openrouter_fallback_model])):
        if _skip_until.get(model, 0) > time.monotonic():
            attempts.append({"model": model, "ok": False, "error": "skipped", "status": None, "ms": 0})
            continue
        t0 = time.perf_counter()
        try:
            data = _post(model, payload)
            if not (data.get("choices") or [{}])[0].get("message"):  # 200 carrying an upstream error, or no choices
                raise ValueError(f"no choices in reply: {str(data.get('error'))[:200]}")
            attempts.append({"model": model, "ok": True, "ms": round((time.perf_counter() - t0) * 1000)})
            return data, {"model": model, "attempts": attempts}
        except (httpx.HTTPError, ValueError) as e:  # timeout, connect, 4xx/5xx/429, bad JSON body
            status = e.response.status_code if isinstance(e, httpx.HTTPStatusError) else None
            if status in (401, 402, 403):  # key, credit or access problem
                _skip_until[model] = time.monotonic() + SKIP_S
            attempts.append({"model": model, "ok": False, "error": type(e).__name__, "status": status,
                             "ms": round((time.perf_counter() - t0) * 1000)})
            log.warning("llm call failed", extra={"fields": {"model": model, "error": type(e).__name__, "status": status}})
    why = ", ".join(f"{a['model']} {a['status'] or a['error']}" for a in attempts)
    raise LLMUnavailable(f"all models failed ({why})", attempts)


def _content(data: dict) -> str:
    return data["choices"][0]["message"].get("content") or ""


def _parse(content: str, schema: type[BaseModel]) -> BaseModel:
    return schema.model_validate(json.loads(content))


def chat_json(system: str, user: str, schema: type[BaseModel]) -> tuple[BaseModel, dict]:
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    payload = {"messages": messages, "temperature": 0, "response_format": {"type": "json_object"}}
    data, meta = complete(payload)
    content = _content(data)
    try:
        return _parse(content, schema), {**meta, "repaired": False}
    except (ValueError, ValidationError, KeyError) as first_error:
        repair = {**payload, "messages": [*messages, {"role": "assistant", "content": content}, {
            "role": "user",
            "content": "Your reply was not valid. Return only valid JSON for this schema, nothing else.\n"
                       f"Schema: {json.dumps(schema.model_json_schema())}\nError: {str(first_error)[:300]}",
        }]}
        try:
            fixed = _content(_post(meta["model"], repair))
            return _parse(fixed, schema), {**meta, "repaired": True}
        except (httpx.HTTPError, ValueError, ValidationError, KeyError) as e:
            raise LLMUnavailable(f"invalid JSON after repair: {type(e).__name__}", meta["attempts"]) from e
