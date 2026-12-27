from io import BytesIO
from unittest.mock import Mock

import docx
import pytest

from documind.ingest.loader import load_document
from documind.quality.pipeline import run_pipeline
from documind.rag.chunking import chunk_pages
from documind.rag.index import build_index, search_index
from documind.rag.qa import build_context, filter_citations
from documind.utils.export import create_txt_bytes


@pytest.mark.parametrize("size, overlap", [(0, 0), (-1, 0), (50, 50), (50, 51), (50, -1)])
def test_invalid_window_is_rejected_before_iteration(size, overlap):
    with pytest.raises(ValueError):
        chunk_pages([], size, overlap)


def test_context_budget_counts_headers_and_separators():
    chunk = {"page": 1, "text": "content" * 10, "chunk_id": "doc"}
    budget = len(build_context([chunk])) * 2
    assert len(build_context([chunk, chunk], budget)) <= budget
    assert build_context([chunk], 22).startswith("[p1|doc] content")
    assert build_context([chunk], 1) == ""


def test_invalid_citation_does_not_discard_valid_siblings():
    pages = [{"page_number": 1, "text": "Hello world"}]
    valid = {"page": 1, "snippet": "world"}
    bad = [{"page": [], "snippet": "world"}, {"page": True, "snippet": "world"},
           {"page": 1, "snippet": ["world"]}, {"page": 1, "snippet": " "}]
    assert filter_citations([*bad, valid], pages) == [valid]


def test_invalid_index_vectors_do_not_produce_fake_matches():
    pages = [{"page_number": 1, "text": "Korean document " * 10}]
    client = Mock()
    client.embed_texts.return_value = [[]]
    assert build_index(client, pages) is None
    for vectors in ([[0.2]], [[0.2, 0.3]], [[0.2], []]):
        assert search_index({"chunks": pages * 2, "embeddings": vectors}, [1.0]) == []


@pytest.mark.parametrize("encode", [create_txt_bytes, lambda text: text.encode("cp949")])
def test_korean_text_import(encode):
    text = "한글 예시 문서"
    assert load_document(encode(text), "test.txt")["pages"][0]["text"] == text


def test_docx_preserves_tables_in_reading_order():
    doc = docx.Document()
    doc.add_paragraph("이전")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "마감일"
    table.cell(0, 1).text = "이번 주"
    doc.add_paragraph("이후")
    buf = BytesIO()
    doc.save(buf)
    text = load_document(buf.getvalue(), "report.docx")["pages"][0]["text"]
    assert text.split() == ["이전", "마감일", "이번", "주", "이후"]


@pytest.mark.parametrize("file_name", ["empty.txt", "broken.docx"])
def test_unreadable_document_never_looks_like_a_clean_report(file_name):
    report = run_pipeline(b"", file_name)
    assert report.document_meta.scan_level == "HIGH"
    assert report.document_meta.textless_pages == 1


def test_invalid_candidate_category_does_not_break_batch():
    from documind.ai.candidates import extract_ai_candidate

    candidate = {"category": ["logic"], "evidence_snippet": "test"}
    assert extract_ai_candidate("test", "test", candidate, 1) is None


def test_default_evaluation_runs_actual_cases_and_missing_goldens_fail(tmp_path, monkeypatch, capsys):
    import sys
    from scripts import eval as evaluation

    monkeypatch.setattr(sys, "argv", ["eval.py"])
    assert evaluation.main() == 0
    assert "consent_boilerplate" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["eval.py", "--fixtures-dir", str(tmp_path)])
    assert evaluation.main() != 0
    (tmp_path / "unknown.json").write_text('{"pages":[]}')
    assert evaluation.main() != 0


def test_markdown_and_exports_round_trip():
    from documind.utils.export import create_docx_bytes, create_pdf_bytes, create_zip_bytes
    from zipfile import ZipFile

    text = "가격은 2,000원입니다. <신청> & 승인"
    assert load_document(text.encode(), "original.MD")["pages"][0]["text"] == text
    files = {"report.txt": create_txt_bytes(text), "report.docx": create_docx_bytes(text),
             "report.pdf": create_pdf_bytes(text)}
    with ZipFile(BytesIO(create_zip_bytes(files))) as archive:
        for name in files:
            result = load_document(archive.read(name), name)
            assert result["pages"][0]["text"].strip() == text


def test_scanned_and_text_pages_without_ocr_runtime(monkeypatch):
    from documind.anti.ingest import pdf_loader

    blank, text = Mock(), Mock()
    blank.extract_text.return_value = ""
    text.extract_text.return_value = "This text page must survive a missing OCR runtime."
    source = Mock(pages=[blank, text])
    from contextlib import nullcontext
    monkeypatch.setattr(pdf_loader.pdfplumber, "open", lambda _: nullcontext(source))
    monkeypatch.setattr(pdf_loader.pytesseract, "image_to_string",
                        Mock(side_effect=pdf_loader.pytesseract.TesseractNotFoundError()))
    [result] = pdf_loader.load_pdf_with_ocr("demo.pdf")
    assert result.metadata["page"] == 2
    source.pages = [blank]
    with pytest.raises(pdf_loader.pytesseract.TesseractNotFoundError):
        pdf_loader.load_pdf_with_ocr("demo.pdf")


def test_rag_evaluation_counts_embedding_failure_as_miss(monkeypatch, capsys):
    import sys
    from scripts import rag_eval

    pages = [{"page_number": 1, "text": "Workshop schedule for a week of applied science classes."}]
    questions = [{"question": f"workshop {i}", "expected_page": 1} for i in range(2)]
    client = Mock()
    client.is_available.return_value = True
    client.embed_texts.side_effect = [[[1.0]], [[]], [[1.0]]]
    client.rag_qa.return_value = {
        "answer": {"ko": "일정"}, "citations": [{"page": 1, "snippet": "Workshop"}],
    }
    monkeypatch.setattr(sys, "argv", ["rag_eval.py", "--pages", "pages", "--questions", "cases"])
    monkeypatch.setattr(rag_eval, "_load_pages", lambda _: pages)
    monkeypatch.setattr(rag_eval, "_load_questions", lambda _: questions)
    monkeypatch.setattr(rag_eval, "OpenAIClient", lambda: client)
    assert rag_eval.main() == 1
    assert "(1/2)" in capsys.readouterr().out
