"""Offline integration tests for the optimizer and document RAG stores."""

import time
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

import chromadb
import pytest

from documind.ai import embeddings
from documind.ai.client import OpenAIClient
from documind.utils import db
from documind.utils import best_practice_manager as practices


# In bare mode st.form mutates Streamlit's shared root container. The helper
# tests need no form, and AppTest should create its own widgets on each run.
with patch("streamlit.form", return_value=nullcontext()):
    from documind.app.views import analy_app as app


@pytest.fixture
def chroma(tmp_path):
    return chromadb.PersistentClient(path=str(tmp_path / "chroma"))


@pytest.fixture
def practice_store(chroma, monkeypatch):
    monkeypatch.setattr(practices, "_CLIENT", chroma)
    monkeypatch.setattr(practices, "_COLLECTION_CACHE", {})
    monkeypatch.setattr(practices, "get_default_embedding_provider", lambda: "OpenAI")

    monkeypatch.setattr(practices, "_EMBEDDER_CACHE", {})
    practices._cached_embedding.cache_clear()
    yield chroma
    practices._cached_embedding.cache_clear()


@pytest.fixture
def store(practice_store, monkeypatch):
    def embed(provider, text):
        return (1.0, 0.0) if text in {"gravity", "spacetime"} else (0.0, 1.0)

    monkeypatch.setattr(practices, "_embed_text", embed)
    return practice_store


def archive(text, rewritten, *, provider=None, score=96):
    return practices.archive_best_practice(
        {
            "original_text": text,
            "rewritten_text": rewritten,
            "target_level": "expert",
            "analysis": {"score": score},
        },
        embedding_provider=provider,
    )


def test_archive_score_threshold(store):
    assert not archive("gravity", "too low", score=94)
    assert archive("gravity", "accepted", score=95)
    results = practices.retrieve_best_practices("gravity", "expert")
    assert [item.rewritten_text for item in results] == ["accepted"]


@pytest.mark.parametrize("target", ["expert", "student"])
def test_retrieves_semantic_match_with_target_or_fallback(store, target):
    assert archive("gardening", "growing plants")
    assert archive("spacetime", "curved spacetime")
    assert archive("gravity", "different provider", provider="Ollama")
    results = practices.retrieve_best_practices("gravity", target, n=2)
    assert [item.rewritten_text for item in results] == ["curved spacetime", "growing plants"]


def test_pii_masking(store):
    text = "Contact test@example.com or 010-1234-5678."
    assert archive(text, text)
    [item] = practices.retrieve_best_practices("contact", "expert")
    assert item.original_text == item.rewritten_text == "Contact *** or ***."


def test_vector_similarity_breaks_keyword_tie(store):
    # Chroma returns these IDs in order on get(); only vector distance favors b.
    collection = practices._get_collection(provider="OpenAI")
    collection.add(
        ids=["a", "b"], documents=["unrelated", "relevant"],
        metadatas=[{"target_level": "expert", "original_text": "example", "score": 96}] * 2,
        embeddings=[[0.0, 1.0], [1.0, 0.0]],
    )
    results = practices.retrieve_best_practices("gravity", "expert", embedding_provider="OpenAI")
    assert [item.id for item in results] == ["b", "a"]


@pytest.fixture
def rag_collection(chroma, monkeypatch):
    # Use the app's collection settings, with persistence redirected to tmp_path.
    monkeypatch.setattr(chromadb, "PersistentClient", lambda path: chroma)
    return app._get_chroma_collection()


@pytest.fixture
def qa_client():
    client = Mock(spec=OpenAIClient)
    client.is_available.return_value = False
    client.embed_texts.side_effect = lambda texts: [[1.0, 0.0] for _ in texts]
    client.rag_qa.return_value = {"answer": {}, "citations": []}
    return client


def index_pages(client, pages, *, owner="alice", file_hash="guide", lang="en", provider="OpenAI"):
    owner_key = app._rag_owner_key(owner, file_hash, lang, provider)
    collection = app._build_chroma_index(
        client, pages, owner_key, "guide.txt", file_hash, lang, provider, owner,
    )
    assert collection is not None


def ask(client, collection, pages, *, is_admin=False):
    owner_key = app._rag_owner_key("alice", "guide", "en", "OpenAI")
    return app._run_rag_qa(
        client, "needle", pages, collection, owner_key, top_k=5, language="en",
        scan_level="NONE", file_hash="guide", embedding_provider="OpenAI", is_admin=is_admin,
    )


@pytest.mark.parametrize("is_admin", [False, True], ids=["user", "admin"])
def test_document_qa_and_index_management_use_the_same_scope(rag_collection, qa_client, is_admin):
    rows = [
        ("alice", "guide", "en", "OpenAI"),
        ("bob", "guide", "en", "OpenAI"),
        ("alice", "other", "en", "OpenAI"),
        ("alice", "guide", "ko", "OpenAI"),
        ("alice", "guide", "en", "Ollama"),
    ]
    pages = []
    for page_number, (owner, file_hash, lang, provider) in enumerate(rows, 1):
        page = {
            "page_number": page_number,
            "text": f"This reference page covers the workshop schedule for group {page_number}.",
        }
        index_pages(qa_client, [page], owner=owner, file_hash=file_hash, lang=lang, provider=provider)
        pages.append(page)

    expected = {1, 2} if is_admin else {1}
    result = ask(qa_client, rag_collection, pages[:1], is_admin=is_admin)
    assert {cite["page"] for cite in result["citations"]} == expected
    context = qa_client.rag_qa.call_args.kwargs["context"]
    assert {p["page_number"] for p in pages if p["text"] in context} == expected
    owner_key = app._rag_owner_key("alice", "guide", "en", "OpenAI")
    scope = app._rag_where_filter(owner_key, "guide", "en", "OpenAI", is_admin)
    assert app._rag_stats_for_filter(rag_collection, scope) == (len(expected), len(expected))
    assert app._delete_rag_entries(rag_collection, scope) == len(expected)
    remaining = {meta["page"] for meta in rag_collection.get()["metadatas"]}
    assert remaining == {1, 2, 3, 4} - expected
    assert [meta["page"] for meta in app._get_chroma_collection("Ollama").get()["metadatas"]] == [5]


def test_document_qa_ranks_cosine_matches_across_distance_one(rag_collection, qa_client):
    pages = [
        {"page_number": 1, "text": "The morning session covers field observations and regional records."},
        {"page_number": 2, "text": "The evening session covers regional surveys and archive methods."},
        {"page_number": 3, "text": "The afternoon session covers coastal sampling and bird habitats."},
    ]
    vectors = {
        pages[0]["text"]: [0.2, 0.979796],
        pages[1]["text"]: [-0.1, 0.994987],
        pages[2]["text"]: [0.6, 0.8],
    }
    qa_client.embed_texts.side_effect = lambda texts: [vectors.get(text, [1.0, 0.0]) for text in texts]
    index_pages(qa_client, pages)

    result = ask(qa_client, rag_collection, pages)
    # Page 2 (cosine similarity -0.1) falls below the standard Q&A threshold.
    assert [cite["page"] for cite in result["citations"]] == [3, 1]
    assert [cite["score"] for cite in result["citations"]] == pytest.approx([0.6, 0.2])
    context = qa_client.rag_qa.call_args.kwargs["context"]
    assert pages[1]["text"] not in context


@pytest.mark.parametrize("failed_response", [[], [[]]], ids=["empty-batch", "empty-vector"])
def test_optimization_archive_retries_failed_embedding(practice_store, tmp_path, monkeypatch, failed_response):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "cache.db")
    monkeypatch.setattr(db.SQLiteManager, "_instance", None)
    monkeypatch.setattr(embeddings, "db_manager", db.SQLiteManager())
    monkeypatch.setattr(app.st, "session_state", {"embedding_provider": "Ollama"})
    remote = Mock(side_effect=[failed_response, [[1.0, 0.0]]])
    monkeypatch.setattr(embeddings.OllamaEmbedder, "embed_texts", remote)
    result = {
        "original_text": "Workshop timetable", "rewritten_text": "Workshop schedule",
        "analysis": {"score": 97}, "target_level": "expert",
    }

    app._archive_optim_result(result)
    collection = practices._get_collection(provider="Ollama")
    assert collection.count() == 0
    app._archive_optim_result(result)
    assert collection.count() == 1
    [item] = practices.retrieve_best_practices("Workshop timetable", "expert", embedding_provider="Ollama")
    assert item.rewritten_text == "Workshop schedule"
    assert remote.call_count == 2


def test_ttl_removes_only_expired_chunks(chroma):
    collection = chroma.create_collection("rag_ttl")
    now = time.time()
    collection.add(
        ids=["expired", "fresh"], documents=["old", "new"],
        metadatas=[{"created_at": now - 2 * 86400}, {"created_at": now}],
        embeddings=[[1.0, 0.0]] * 2,
    )
    assert app._cleanup_rag_ttl(collection, days=0) == 0
    assert app._cleanup_rag_ttl(collection, days=1) == 1
    assert collection.get()["ids"] == ["fresh"]
    assert app._cleanup_rag_ttl(collection, days=1) == 0


def test_provider_dimension_change_on_same_document(rag_collection, qa_client):
    pages = [{"page_number": 1, "text": "Study guide for students interested in history and geography."}]
    index_pages(qa_client, pages)
    qa_client.embed_texts.side_effect = lambda texts: [[0.5, 0.3, 0.1] for _ in texts]
    index_pages(qa_client, pages, provider="Ollama")
    assert rag_collection.count() == 1
    assert app._get_chroma_collection("Ollama").count() == 1


def test_partial_index_is_retried_and_stale_chunks_removed(rag_collection, qa_client):
    pages = [{"page_number": i, "text": "School enrollment and scholarship application procedures."} for i in (1, 2)]
    qa_client.embed_texts.side_effect = None
    qa_client.embed_texts.return_value = [[1.0, 0.0], []]
    args = (qa_client, pages, "key", "guide.txt", "digest", "ko", "OpenAI", "demo")
    assert app._build_chroma_index(*args) is None
    assert rag_collection.count() == 0
    qa_client.embed_texts.return_value = [[1.0, 0.0]] * 2
    assert app._build_chroma_index(*args).count() == 2
    qa_client.embed_texts.return_value = []
    assert app._build_chroma_index(*args, force_reindex=True) is None
    assert rag_collection.count() == 2
    qa_client.embed_texts.return_value = [[1.0, 0.0]]
    assert app._build_chroma_index(qa_client, pages[:1], *args[2:], force_reindex=True).count() == 1


def test_optim_extracts_pdf_without_missing_import():
    sample = next((Path(__file__).resolve().parents[2] / "sample_pdfs").glob("1_*.pdf"))
    assert app._extract_text_for_optim(sample.read_bytes(), sample.name)
