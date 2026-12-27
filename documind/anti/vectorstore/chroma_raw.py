import hashlib
import json
import os
from pathlib import Path

from documind.utils.pydantic_compat import patch_pydantic_v1_for_chromadb


PERSIST_DIR = str(Path(__file__).resolve().parents[3] / "chroma_raw")


os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")

def _get_embedding():
    from langchain_community.embeddings import SentenceTransformerEmbeddings

    return SentenceTransformerEmbeddings(model_name="all-MiniLM-L6-v2")

def save_raw_docs(docs):
    patch_pydantic_v1_for_chromadb()
    from langchain_chroma import Chroma

    embedding = _get_embedding()
    db = Chroma(
        persist_directory=PERSIST_DIR,
        embedding_function=embedding,
        collection_name="langchain",
    )
    db.add_documents(docs)
    return db

def get_chroma():
    patch_pydantic_v1_for_chromadb()
    from langchain_chroma import Chroma

    embedding = _get_embedding()
    return Chroma(
        persist_directory=PERSIST_DIR,
        embedding_function=embedding,
        collection_name="langchain",
    )


def document_retriever(chunks, k: int, user_id: str | None = None):
    """Search only the current document and reuse IDs on identical reruns."""
    owner = user_id or "anonymous"
    digest = hashlib.sha256()
    digest.update(json.dumps(owner).encode())
    for chunk in chunks:
        digest.update(json.dumps([chunk.page_content, chunk.metadata], sort_keys=True).encode())
    scope = digest.hexdigest()
    documents = [
        chunk.model_copy(update={"metadata": {**chunk.metadata, "chunk_set": scope, "user_id": owner}})
        for chunk in chunks
    ]
    db = get_chroma()
    db.add_documents(documents, ids=[f"{scope}:{i}" for i in range(len(documents))])
    return db.as_retriever(search_kwargs={"k": k, "filter": {"chunk_set": scope}})
