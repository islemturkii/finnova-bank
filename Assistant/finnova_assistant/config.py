"""Settings of the assistant. Every value can be changed with an environment variable."""

import os
from dataclasses import dataclass, field

ASSISTANT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _env(name, default):
    return os.environ.get(name, default)


@dataclass
class Settings:
    # Ollama runs the models on this computer (https://ollama.com)
    ollama_url: str = field(default_factory=lambda: _env("OLLAMA_HOST", "http://localhost:11434"))
    llm_model: str = field(default_factory=lambda: _env("FINNOVA_LLM_MODEL", "qwen3:4b-instruct"))
    embedding_model: str = field(default_factory=lambda: _env("FINNOVA_EMBED_MODEL", "nomic-embed-text"))

    # LLM settings. Low temperature: the answer should follow the documents, not be creative.
    temperature: float = field(default_factory=lambda: float(_env("FINNOVA_TEMPERATURE", "0.2")))
    # Ollama's default context window is small; 8K tokens fits the prompt, 4 chunks and the answer
    num_ctx: int = field(default_factory=lambda: int(_env("FINNOVA_NUM_CTX", "8192")))
    max_answer_tokens: int = field(default_factory=lambda: int(_env("FINNOVA_MAX_TOKENS", "512")))

    # Retrieval: how many chunks go into the prompt
    top_k: int = field(default_factory=lambda: int(_env("FINNOVA_TOP_K", "4")))

    # Splitting the documents into chunks
    chunk_size: int = 900
    chunk_overlap: int = 120

    # Files
    policy_dir: str = field(default_factory=lambda: _env(
        "FINNOVA_POLICY_DIR", os.path.join(ASSISTANT_DIR, "policies")))
    vectorstore_dir: str = field(default_factory=lambda: _env(
        "FINNOVA_VECTORSTORE_DIR", os.path.join(ASSISTANT_DIR, "vectorstore")))
    collection_name: str = "finnova_policies"
