"""Offline application tests. All records and files belong to the test fixture."""
from pathlib import Path
from unittest.mock import Mock

import chromadb
import pytest
from langchain_core.documents import Document
from langchain_core.runnables import RunnableLambda
from streamlit.testing.v1 import AppTest

from documind.anti.rag import chain
from documind.utils.db import db_manager

ROOT = Path(__file__).resolve().parents[2]
DATA = b"Workshop on qualitative study design and a group project schedule." * 2


@pytest.fixture
def ui(tmp_path, monkeypatch):
    for key in ("OPENAI_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(db_manager, "db_path", tmp_path / "ui.db")
    db_manager._init_db()
    chroma = chromadb.PersistentClient(path=str(tmp_path / "chroma"))
    monkeypatch.setattr(chromadb, "PersistentClient", lambda **kwargs: chroma)
    at = AppTest.from_file(str(ROOT / "documind/app/main.py"), default_timeout=20)
    at.session_state["auth_status"] = True
    at.session_state["username"] = "demo"
    at.session_state["role"] = "user"
    at.run()
    assert not at.exception
    return at


def analyze(ui):
    ui.file_uploader[0].upload("demo.txt", DATA).run()
    ui.button[0].click().run()
    assert not ui.exception and not ui.error


def test_replacing_upload_resets_all_results_before_render(ui):
    analyze(ui)
    assert ui.session_state["report"].document_meta.file_name == "demo.txt"
    ui.session_state["anti_result"] = "stale"
    ui.session_state["anti_prev_result"] = "stale"
    ui.file_uploader[0].clear().upload("demo.txt", DATA.lower()).run()
    assert not ui.exception
    assert ui.session_state["report"] is None
    assert ui.session_state["normalized_pages"] is None
    assert "anti_result" not in ui.session_state
    assert "anti_prev_result" not in ui.session_state


def test_removed_upload_does_not_keep_analysis(ui):
    analyze(ui)
    ui.file_uploader[0].clear().run()
    assert ui.session_state["report"] is None


def test_repeat_rewrite_history_and_download_without_original(ui, monkeypatch):
    from documind.target_optimizer import optimizer
    from documind.actor_critic import orchestrator

    monkeypatch.setattr(optimizer, "retrieve_best_practices", lambda *a, **kw: [])
    monkeypatch.setattr(optimizer, "call_llm", lambda *_: '{"actions":[]}')
    replies = iter(["first", '{"score":92}', "worse", '{"score":84}',
                    "second", '{"score":94}', "worse", '{"score":84}'])
    monkeypatch.setattr(orchestrator, "call_llm", lambda *_: next(replies))
    ui.radio(key="mode_menu").set_value("optim").run()
    analyze(ui)
    assert ui.session_state["optim_result"]["rewritten_text"] == "first"
    ui.button[0].click().run()
    assert not ui.exception
    assert ui.session_state["optim_result"]["rewritten_text"] == "second"
    ui.run()
    history = db_manager.get_user_history("demo")
    assert len(history) == 2
    ui.radio(key="mode_menu").set_value("quality").run()
    assert not ui.exception and not ui.error
    assert len([b for b in ui.get("download_button") if b.label == "💾 Download TXT"]) == 2
    ui.button(key=f"load_hist_{history[-1]['id']}").click().run()
    assert not ui.exception and not ui.error
    assert ui.session_state["optim_result"]["rewritten_text"] == "first"
    assert ui.file_uploader[0].value is None
    assert ui.radio(key="mode_menu").value == "optim"
    assert len(db_manager.get_user_history("demo")) == 2


def test_anti_index_is_recorded_after_success(ui):
    ui.radio(key="mode_menu").set_value("anti").run()
    analyze(ui)
    assert ui.session_state["anti_indexed"]
    [item] = db_manager.get_user_history("demo")
    assert db_manager.get_history_detail(item["id"])["status"] == "indexed"


@pytest.mark.parametrize("factory", [
    chain.get_revision_chain, chain.get_revision_critic_chain,
    chain.get_revision_refine_chain, chain.get_antithesis_refine_chain,
])
def test_anti_retrieval_receives_plain_text(factory):
    def retrieve(query):
        assert isinstance(query, str) and "review text" in query
        return [Document(page_content="relevant source", metadata={"page": 1})]

    def answer(prompt):
        assert "relevant source" in prompt.to_string()
        return "ok"

    pipeline = factory(RunnableLambda(answer), RunnableLambda(retrieve))
    assert pipeline.invoke({"antithesis": "review text", "revision": "draft", "review": "feedback"}) == "ok"


@pytest.mark.parametrize("review, expected", [
    ("- verdict: FAIL\n- score: 99", False),
    ("- verdict: PASS\n- score: 10", False),
    ("- verdict: PASS\n- score: 85", True),
    ("**verdict**: PASS\n**score**: 96/100", True),
    ("no grade", False),
    ("verdict: PASS\nscore: 135", False),
])
def test_review_requires_a_valid_verdict_and_score(review, expected):
    assert chain.review_passed(review, 85) is expected


def test_two_failures_leave_last_reviewed_text(ui, monkeypatch):
    from documind.anti.rag import claude

    ui.radio(key="mode_menu").set_value("anti").run()
    analyze(ui)
    actor = Mock(side_effect=["draft (p1)", "refined (p1)"])
    critic = Mock(return_value="verdict: FAIL\nscore: 32")
    ui.session_state["anti_llm"] = RunnableLambda(lambda x: actor(x))
    ui.session_state["anti_retriever"] = RunnableLambda(lambda _: [Document(page_content="test", metadata={"page": 1})])
    monkeypatch.setattr(claude, "get_claude_critic", lambda: RunnableLambda(lambda x: critic(x)))
    next(b for b in ui.button if b.label == "실행").click().run()
    assert not ui.exception
    assert ui.session_state["anti_result"] == "refined (p1)"
    assert ui.session_state["anti_quality_passed"] is False
    assert actor.call_count == critic.call_count == 2


def test_critical_review_only_searches_current_chunks(tmp_path, monkeypatch):
    from documind.anti.vectorstore import chroma_raw
    from langchain_core.embeddings import Embeddings

    class FakeEmbedder(Embeddings):
        def embed_documents(self, texts):
            return [[1.0, 0.0] for _ in texts]

        def embed_query(self, text):
            return [1.0, 0.0]

    monkeypatch.setattr(chroma_raw, "PERSIST_DIR", str(tmp_path / "critical"))
    monkeypatch.setattr(chroma_raw, "_get_embedding", FakeEmbedder)
    for name in ("first", "second", "second"):
        doc = Document(page_content=name, metadata={"page": 1, "source": "demo.txt"})
        retriever = chroma_raw.document_retriever([doc], 3, "demo")
        assert [item.page_content for item in retriever.invoke("what")] == [name]
    assert len(chroma_raw.get_chroma().get()["ids"]) == 2


def test_restore_quality_on_a_different_upload(ui):
    analyze(ui)
    [saved] = db_manager.get_user_history("demo")
    ui.file_uploader[0].clear().upload("other.txt", b"other content " * 8).run()
    ui.button(key=f"load_hist_{saved['id']}").click().run()
    assert not ui.exception and not ui.error
    assert ui.session_state["report"].document_meta.file_name == "demo.txt"
    assert ui.session_state["file_hash"] == saved["file_hash"]
    assert ui.session_state["normalized_pages"] is None
    assert ui.file_uploader[0].value is None


def test_database_explorers_render_on_empty_stores(ui):
    for section in ("sqlite", "chroma"):
        ui.radio(key="mode_menu").set_value(section).run()
        assert not ui.exception and not ui.error
