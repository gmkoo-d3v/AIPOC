"""Adapt plain text, Markdown and DOCX to the common page structure."""

from __future__ import annotations

import logging
from io import BytesIO

import docx
from docx.table import Table

logger = logging.getLogger(__name__)


def decode_text(file_bytes: bytes) -> str:
    for encoding in ("utf-8-sig", "cp949"):
        try:
            return file_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return file_bytes.decode("latin-1")


def _single_page(text: str, file_name: str) -> dict:
    empty = not text.strip()
    return {
        "pages": [{"page_number": 1, "text": text}],
        "meta": {
            "file_name": file_name,
            "page_count": 1,
            "textless_pages": int(empty),
            "raw_char_count": len(text),
            "scan_like": empty,
            "scan_like_ratio": float(empty),
            "scan_level": "HIGH" if empty else "NONE",
        },
    }


def load_text(file_bytes: bytes, file_name: str) -> dict:
    return _single_page(decode_text(file_bytes), file_name)


def load_docx(file_bytes: bytes, file_name: str) -> dict:
    """Read body paragraphs and tables in document order."""
    try:
        doc = docx.Document(BytesIO(file_bytes))
        lines = []
        for block in doc.iter_inner_content():
            if isinstance(block, Table):
                for row in block.rows:
                    lines.append("\t".join(cell.text for cell in row.cells))
            else:
                lines.append(block.text)
        return _single_page("\n".join(lines), file_name)
    except Exception as exc:
        logger.warning("DOCX extraction failed (%s)", type(exc).__name__)
        return _single_page("", file_name)
