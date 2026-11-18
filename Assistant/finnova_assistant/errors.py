"""Turn Ollama connection problems into messages that say what to do."""


class AssistantUnavailable(Exception):
    """Ollama is not running or a model is missing. The message tells the user how to fix it."""


def explain(exc, settings):
    """Return an AssistantUnavailable for known Ollama problems, or None for other errors."""
    try:
        import httpx
        connect_errors = (ConnectionError, httpx.ConnectError, httpx.ConnectTimeout)
    except ImportError:   # pragma: no cover
        connect_errors = (ConnectionError,)

    if isinstance(exc, connect_errors):
        return AssistantUnavailable(
            f"Ollama is not running at {settings.ollama_url}. Start the Ollama app "
            "(or run: ollama serve) and try again.")

    status = getattr(exc, "status_code", None)
    text = str(getattr(exc, "error", exc))
    if status == 404 or "not found" in text.lower():
        for model in (settings.llm_model, settings.embedding_model):
            if model.split(":")[0] in text:
                return AssistantUnavailable(f"The model {model} is not installed. Run: ollama pull {model}")
        return AssistantUnavailable(
            f"A model is missing. Run: ollama pull {settings.llm_model} && "
            f"ollama pull {settings.embedding_model}")
    return None
