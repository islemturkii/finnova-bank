"""Flask blueprint with the assistant endpoints. API/app.py registers it under /api/v1,
so the same bearer token protects it as the rest of the API.

    POST /api/v1/assistant/ask     {"question": "..."}  ->  answer with sources
    GET  /api/v1/assistant/status  models, Ollama and vector store state

LangChain is only imported on the first request. So the rest of the API (and its
tests) keep working on a computer where the assistant packages are not installed.
"""

import threading
from datetime import datetime, timezone

from flask import Blueprint, jsonify, request

MAX_QUESTION_LENGTH = 500

assistant_bp = Blueprint("assistant", __name__)

_assistant = None
_lock = threading.Lock()


class NotInstalled(Exception):
    pass


def set_assistant(assistant):
    """Use another assistant object (the tests use a fake one)."""
    global _assistant
    _assistant = assistant


def get_assistant():
    global _assistant
    with _lock:
        if _assistant is None:
            try:
                from .rag import FinNovaAssistant
            except ImportError as e:
                raise NotInstalled(str(e)) from e
            _assistant = FinNovaAssistant()
        return _assistant


def error(status, code, message):
    # same error format as the rest of the FinNova API
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return jsonify({"status": status, "error": code, "message": message, "timestamp": now}), status


NOT_INSTALLED_MESSAGE = ("The assistant packages are not installed. "
                         "Run: pip install -r ../Assistant/requirements.txt")


@assistant_bp.post("/assistant/ask")
def ask():
    if not request.is_json:
        return error(415, "UNSUPPORTED_MEDIA_TYPE", "Content-Type must be application/json")
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error(400, "VALIDATION_ERROR", "the body must be a JSON object")
    question = data.get("question")
    if not isinstance(question, str) or not question.strip():
        return error(400, "VALIDATION_ERROR", "question is required")
    question = question.strip()
    if len(question) > MAX_QUESTION_LENGTH:
        return error(400, "VALIDATION_ERROR", f"question can be at most {MAX_QUESTION_LENGTH} characters")

    from .errors import AssistantUnavailable
    try:
        answer = get_assistant().ask(question)
    except NotInstalled:
        return error(503, "ASSISTANT_NOT_INSTALLED", NOT_INSTALLED_MESSAGE)
    except AssistantUnavailable as e:
        return error(503, "ASSISTANT_UNAVAILABLE", str(e))
    return jsonify(answer.to_json())


@assistant_bp.get("/assistant/status")
def status():
    try:
        return jsonify(get_assistant().status())
    except NotInstalled:
        return error(503, "ASSISTANT_NOT_INSTALLED", NOT_INSTALLED_MESSAGE)
