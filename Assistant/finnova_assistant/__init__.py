"""FinNova Bank financial assistant: RAG over the bank's policy documents.

    policies/*.md  --split-->  chunks  --nomic-embed-text-->  ChromaDB
    question  --retrieve top chunks-->  Qwen3 4B (Ollama)  -->  answer with sources

Modules:
    config  settings (models, paths), all can be changed with environment variables
    ingest  load and split the policy documents, build the Chroma vector store
    rag     the assistant: retrieve, build the prompt, call the LLM
    routes  Flask blueprint with the API endpoints, used by API/app.py
"""
