import json
import os
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

# Tests need a real Postgres: the invariants under test live in the schema.
os.environ.setdefault("DATABASE_URL", os.environ.get("TEST_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/aidroute_test"))
os.environ["OPENROUTER_API_KEY"] = ""  # beats a real key in ../.env: tests never call the live API

from app.config import get_settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.pipeline import llm as llm_module  # noqa: E402


@pytest.fixture(scope="session")
def client():
    get_settings.cache_clear()
    with TestClient(create_app()) as c:
        yield c


def new_session() -> dict[str, str]:
    return {"X-Session-ID": str(uuid.uuid4())}


@pytest.fixture
def session_headers() -> dict[str, str]:
    return new_session()


def reply(content: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": content}}]})


class FakeLLM:
    """Scripted OpenRouter: one handler per expected call, records model + messages of each call."""

    def __init__(self, *handlers):
        self.handlers = list(handlers)
        self.calls: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.calls.append(body)
        assert request.headers["authorization"] == "Bearer test-key"
        if not self.handlers:  # unscripted call: behave like an LLM outage
            return httpx.Response(503)
        handler = self.handlers.pop(0)
        if isinstance(handler, Exception):
            raise handler
        return handler


@pytest.fixture
def fake_llm(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "openrouter_api_key", "test-key")
    monkeypatch.setattr(s, "openrouter_model", "primary-model")
    monkeypatch.setattr(s, "openrouter_fallback_model", "fallback-model")
    monkeypatch.setattr(llm_module, "_skip_until", {})

    from app.pipeline import llm

    def install(*handlers):
        fake = FakeLLM(*handlers)
        monkeypatch.setattr(llm, "_transport", httpx.MockTransport(fake))
        return fake
    return install




def tool_call(name: str, args: dict, call_id: str = "c1") -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {
        "role": "assistant", "content": None,
        "tool_calls": [{"id": call_id, "type": "function",
                        "function": {"name": name, "arguments": json.dumps(args)}}]}}]})


def submit(client, h, text, source="src-1"):
    r = client.post("/v1/reports", headers=h, json={"text": text, "source": source})
    assert r.status_code == 200, r.text
    return r.json()
