"""Load the policy documents, split them into chunks and store their embeddings in ChromaDB.

Run it once after changing the documents (the assistant also does it by itself
when the documents changed):

    python -m finnova_assistant.ingest            # build the vector store if needed
    python -m finnova_assistant.ingest --rebuild  # always build it again
"""

import argparse
import glob
import hashlib
import json
import os
import time

from langchain_core.documents import Document
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

from .config import Settings

INDEX_FILE = "index.json"   # remembers which documents and settings the store was built from


# ---------------------------------------------------------------------------
# Embeddings
# ---------------------------------------------------------------------------

def make_embeddings(settings):
    """Embedding model served by Ollama.

    nomic-embed-text was trained with task prefixes: "search_document: " for the
    texts we store and "search_query: " for the question. Using them gives better
    retrieval, so we add them for nomic models.
    """
    from langchain_ollama import OllamaEmbeddings

    class PrefixedOllamaEmbeddings(OllamaEmbeddings):
        def embed_documents(self, texts):
            return super().embed_documents(["search_document: " + t for t in texts])

        def embed_query(self, text):
            # OllamaEmbeddings.embed_query calls self.embed_documents, which would add
            # the document prefix as well, so we call the parent's embed_documents directly
            return OllamaEmbeddings.embed_documents(self, ["search_query: " + text])[0]

    cls = PrefixedOllamaEmbeddings if "nomic" in settings.embedding_model else OllamaEmbeddings
    return cls(model=settings.embedding_model, base_url=settings.ollama_url)


# ---------------------------------------------------------------------------
# Loading and splitting
# ---------------------------------------------------------------------------

def policy_files(settings):
    return sorted(glob.glob(os.path.join(settings.policy_dir, "*.md")))


def load_documents(settings):
    """One Document per policy file. The title is the first '# ' heading."""
    documents = []
    for path in policy_files(settings):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        title = next((line[2:].strip() for line in text.splitlines() if line.startswith("# ")),
                     os.path.basename(path))
        documents.append(Document(page_content=text,
                                  metadata={"source": os.path.basename(path), "title": title}))
    if not documents:
        raise FileNotFoundError(f"No policy documents (*.md) found in {settings.policy_dir}")
    return documents


def split_documents(documents, settings):
    """Split by headings first, so a chunk stays inside one section, then by size.

    Every chunk starts with "Document title > Section", so the chunk still makes
    sense on its own (for the embedding and for the LLM).
    """
    by_heading = MarkdownHeaderTextSplitter(
        headers_to_split_on=[("#", "title"), ("##", "section")], strip_headers=True)
    by_size = RecursiveCharacterTextSplitter(
        chunk_size=settings.chunk_size, chunk_overlap=settings.chunk_overlap)

    chunks = []
    for document in documents:
        for part in by_heading.split_text(document.page_content):
            title = part.metadata.get("title", document.metadata["title"])
            section = part.metadata.get("section", "")
            for piece in by_size.split_text(part.page_content):
                breadcrumb = f"{title} > {section}" if section else title
                chunks.append(Document(
                    page_content=f"{breadcrumb}\n{piece}",
                    metadata={"source": document.metadata["source"], "title": title,
                              "section": section, "chunk": len(chunks)},
                ))
    return chunks


# ---------------------------------------------------------------------------
# Vector store
# ---------------------------------------------------------------------------

def fingerprint(settings):
    """Changes when a document, the embedding model or the chunk settings change."""
    h = hashlib.sha256()
    h.update(f"{settings.embedding_model}|{settings.chunk_size}|{settings.chunk_overlap}".encode())
    for path in policy_files(settings):
        h.update(os.path.basename(path).encode())
        with open(path, "rb") as f:
            h.update(f.read())
    return h.hexdigest()


def read_index_info(settings):
    try:
        with open(os.path.join(settings.vectorstore_dir, INDEX_FILE), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def is_up_to_date(settings):
    info = read_index_info(settings)
    return bool(info) and info.get("fingerprint") == fingerprint(settings)


def open_store(settings, embeddings):
    from langchain_chroma import Chroma

    return Chroma(
        collection_name=settings.collection_name,
        embedding_function=embeddings,
        persist_directory=settings.vectorstore_dir,
        collection_metadata={"hnsw:space": "cosine"},   # cosine similarity, 1 = same meaning
    )


def build_index(settings=None, embeddings=None, rebuild=False):
    """Make sure the Chroma store matches the policy documents. Returns the open store."""
    settings = settings or Settings()
    embeddings = embeddings or make_embeddings(settings)
    store = open_store(settings, embeddings)
    if not rebuild and is_up_to_date(settings):
        return store

    chunks = split_documents(load_documents(settings), settings)
    store.delete_collection()                       # start from an empty collection
    store = open_store(settings, embeddings)
    store.add_documents(chunks, ids=[f"chunk-{c.metadata['chunk']:04d}" for c in chunks])

    os.makedirs(settings.vectorstore_dir, exist_ok=True)
    info = {
        "fingerprint": fingerprint(settings),
        "embeddingModel": settings.embedding_model,
        "documents": len(policy_files(settings)),
        "chunks": len(chunks),
        "builtAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    with open(os.path.join(settings.vectorstore_dir, INDEX_FILE), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=2)
    return store


def main():
    parser = argparse.ArgumentParser(description="Build the FinNova policy vector store")
    parser.add_argument("--rebuild", action="store_true", help="build it again even if nothing changed")
    args = parser.parse_args()

    settings = Settings()
    up_to_date = is_up_to_date(settings)
    started = time.time()
    build_index(settings, rebuild=args.rebuild)
    info = read_index_info(settings)
    if up_to_date and not args.rebuild:
        print(f"Vector store is up to date: {info['chunks']} chunks from {info['documents']} documents")
    else:
        print(f"Built the vector store in {time.time() - started:.1f} s: {info['chunks']} chunks "
              f"from {info['documents']} documents, embeddings by {settings.embedding_model}")
    print(f"Stored in {settings.vectorstore_dir}")


if __name__ == "__main__":
    main()
