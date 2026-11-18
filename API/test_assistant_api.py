"""The assistant endpoints in the FinNova API: registered under /api/v1 and protected
by the same bearer token. The RAG pipeline itself is tested in Assistant/tests.
These tests use a fake assistant, so they need neither Ollama nor LangChain."""

import pytest

import app as finnova
from finnova_assistant import routes
from finnova_assistant.errors import AssistantUnavailable

AUTH = {"Authorization": "Bearer finnova-demo-token"}


class FakeAssistant:
    def __init__(self, error=None):
        self.error = error

    def ask(self, question):
        if self.error:
            raise self.error

        class FakeAnswer:
            def to_json(self):
                return {"question": question, "answer": "Each EUR account has a daily limit of 2,000.00 EUR [1].",
                        "sources": [{"number": 1, "document": "Payments and Bank Transfers",
                                     "section": "Daily payment limits", "cited": True}],
                        "model": "qwen3:4b-instruct", "durationMs": 10}

        return FakeAnswer()

    def status(self):
        return {"llmModel": "qwen3:4b-instruct", "embeddingModel": "nomic-embed-text"}


@pytest.fixture
def client():
    finnova.app.config["TESTING"] = True
    routes.set_assistant(FakeAssistant())
    yield finnova.app.test_client()
    routes.set_assistant(None)


def test_ask_needs_the_token(client):
    response = client.post("/api/v1/assistant/ask", json={"question": "What is the daily limit?"})
    assert response.status_code == 401


def test_ask(client):
    response = client.post("/api/v1/assistant/ask", json={"question": "What is the daily limit?"}, headers=AUTH)
    assert response.status_code == 200
    body = response.get_json()
    assert "2,000.00 EUR" in body["answer"]
    assert body["sources"][0]["section"] == "Daily payment limits"


def test_ask_validation_uses_the_api_error_format(client):
    response = client.post("/api/v1/assistant/ask", json={"question": ""}, headers=AUTH)
    assert response.status_code == 400
    assert set(response.get_json()) == {"status", "error", "message", "timestamp"}


def test_ask_when_ollama_is_not_running(client):
    routes.set_assistant(FakeAssistant(AssistantUnavailable("Ollama is not running at http://localhost:11434")))
    response = client.post("/api/v1/assistant/ask", json={"question": "Hi"}, headers=AUTH)
    assert response.status_code == 503
    assert response.get_json()["error"] == "ASSISTANT_UNAVAILABLE"


def test_status(client):
    response = client.get("/api/v1/assistant/status", headers=AUTH)
    assert response.get_json()["llmModel"] == "qwen3:4b-instruct"
