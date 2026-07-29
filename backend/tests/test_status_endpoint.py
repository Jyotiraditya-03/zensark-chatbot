# Regression tests for GET /status's reported llm_model - a real bug: it
# used to only distinguish Groq from the Ollama fallback, so after Cerebras
# was added as an alternate provider, the UI's System Status panel kept
# showing the old Groq model name even though Cerebras's gpt-oss-120b was
# what actually answered every chat message.
from fastapi.testclient import TestClient

import api as api_module
from api import app


def test_status_reports_cerebras_model_when_cerebras_is_active(monkeypatch):
    monkeypatch.setattr(api_module, "USE_CEREBRAS_API", True)
    monkeypatch.setattr(api_module, "CEREBRAS_API_KEY", "fake-cerebras-key")
    monkeypatch.setattr(api_module, "CEREBRAS_MODEL", "gpt-oss-120b")
    monkeypatch.setattr(api_module, "USE_GROQ_API", True)
    monkeypatch.setattr(api_module, "GROQ_API_KEY", "fake-groq-key")
    monkeypatch.setattr(api_module, "GROQ_MODEL", "llama-3.3-70b-versatile")

    with TestClient(app) as client:
        resp = client.get("/status")

    assert resp.status_code == 200
    assert resp.json()["llm_model"] == "gpt-oss-120b"


def test_status_falls_back_to_groq_model_when_cerebras_not_configured(monkeypatch):
    monkeypatch.setattr(api_module, "USE_CEREBRAS_API", False)
    monkeypatch.setattr(api_module, "CEREBRAS_API_KEY", "")
    monkeypatch.setattr(api_module, "USE_GROQ_API", True)
    monkeypatch.setattr(api_module, "GROQ_API_KEY", "fake-groq-key")
    monkeypatch.setattr(api_module, "GROQ_MODEL", "llama-3.3-70b-versatile")

    with TestClient(app) as client:
        resp = client.get("/status")

    assert resp.status_code == 200
    assert resp.json()["llm_model"] == "llama-3.3-70b-versatile"


def test_status_falls_back_to_ollama_model_when_no_cloud_provider_configured(monkeypatch):
    monkeypatch.setattr(api_module, "USE_CEREBRAS_API", False)
    monkeypatch.setattr(api_module, "CEREBRAS_API_KEY", "")
    monkeypatch.setattr(api_module, "USE_GROQ_API", False)
    monkeypatch.setattr(api_module, "GROQ_API_KEY", "")
    monkeypatch.setattr(api_module, "LLM_MODEL", "llama3")

    with TestClient(app) as client:
        resp = client.get("/status")

    assert resp.status_code == 200
    assert resp.json()["llm_model"] == "llama3"
