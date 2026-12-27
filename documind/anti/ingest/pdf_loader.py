import re
from io import BytesIO
import pdfplumber
import pytesseract
from langchain_core.documents import Document  # ✅ 이거 유지

def clean_text(text: str) -> str:
    lines = []
    for line in text.splitlines():
        line = line.strip()

        if len(line) < 5:
            continue

        if re.fullmatch(r"[.,·\s]+", line):
            continue

        special_ratio = sum(1 for c in line if not c.isalnum()) / len(line)
        if special_ratio > 0.6:
            continue

        lines.append(line)

    return "\n".join(lines)


def load_pdf_with_ocr(path: str | BytesIO):
    docs = []
    ocr_missing = False

    with pdfplumber.open(path) as pdf:
        for i, page in enumerate(pdf.pages):
            text = page.extract_text()
            source = "pdf"

            # Text PDFs do not require a local OCR runtime. Keep readable
            # pages when a mixed PDF also contains an unreadable scanned page.
            text = (text or "").strip()
            if len(text) < 30 and not ocr_missing:
                try:
                    image = page.to_image(resolution=300).original
                    ocr = pytesseract.image_to_string(image, lang="kor+eng").strip()
                    if len(ocr) > len(text):
                        text = clean_text(ocr) or ocr
                        source = "ocr"
                except pytesseract.TesseractNotFoundError:
                    ocr_missing = True

            if text.strip():
                docs.append(
                    Document(
                        page_content=text,
                        metadata={
                            "page": i + 1,
                            "source": source
                        }
                    )
                )

    if not docs and ocr_missing:
        raise pytesseract.TesseractNotFoundError()
    return docs


def load_pdf(path: str):
    return load_pdf_with_ocr(path)
