"""Document extraction. File contents are data, never instructions."""

from __future__ import annotations

import re
from pathlib import Path

from docx import Document
from pypdf import PdfReader

from app.services.result import blank_result, fail, metric
from app.services.tabular import load_tables, profile_frame


def extract_document(path: str, limit: int = 20000) -> dict:
    extension = Path(path).suffix.lower()
    if extension in {".xlsx", ".csv"}:
        sheets = load_tables(path)
        profiles = [{"sheet": sheet.name, "profile": profile_frame(sheet.frame), "warnings": sheet.warnings} for sheet in sheets]
        preview_lines = []
        for sheet in sheets[:3]:
            preview_lines.append(f"Sheet {sheet.name}, {len(sheet.frame)} rows.")
            preview_lines.extend(sheet.frame.head(8).to_csv(index=False).splitlines())
        return {"kind": "table", "text": "\n".join(preview_lines)[:limit], "pages": profiles, "warnings": []}
    if extension == ".pdf":
        reader = PdfReader(path)
        pages = []
        warnings = []
        for index, page in enumerate(reader.pages[:50], start=1):
            try:
                pages.append({"page": index, "text": page.extract_text() or ""})
            except Exception as exc:
                warnings.append(f"Page {index} could not be read: {exc}")
        if len(reader.pages) > 50:
            warnings.append("Only the first 50 pages were read.")
        text = "\n".join(f"[page {page['page']}] {page['text']}" for page in pages)
        tables = _pdf_tables(path)
        return {"kind": "pdf", "text": text[:limit], "pages": pages, "tables": tables, "warnings": warnings}
    if extension == ".docx":
        document = Document(path)
        paragraphs = [paragraph.text.strip() for paragraph in document.paragraphs if paragraph.text.strip()]
        tables = []
        for table in document.tables:
            rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
            tables.append(rows[:30])
        return {"kind": "docx", "text": "\n".join(paragraphs)[:limit], "pages": paragraphs, "tables": tables, "warnings": []}
    if extension in {".txt", ".eml", ".md"}:
        raw = Path(path).read_text(encoding="utf-8", errors="replace")
        return {"kind": "text", "text": raw[:limit], "pages": [], "warnings": []}
    raise ValueError(f"Unsupported document type: {extension or 'unknown'}.")


def _pdf_tables(path: str) -> list[list[list[str]]]:
    try:
        import pdfplumber
    except ImportError:
        return []
    tables: list[list[list[str]]] = []
    try:
        with pdfplumber.open(path) as pdf:
            for page in pdf.pages[:20]:
                for extracted in page.extract_tables() or []:
                    cleaned = [[str(cell or "").strip() for cell in row] for row in extracted]
                    if cleaned:
                        tables.append(cleaned[:40])
    except Exception:
        return tables
    return tables[:10]


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [part.strip() for part in parts if part and len(part.strip()) > 20]


def answer_documents(files: list[dict], question: str) -> dict:
    """Answer only with passages that appear in the supplied files."""
    if not files:
        return fail("Document answer", "No document was attached, so nothing was answered from outside knowledge.")
    terms = [term.lower() for term in re.findall(r"[A-Za-z0-9]{4,}", question)]
    passages = []
    warnings = []
    for item in files:
        try:
            extracted = extract_document(item["path"])
        except Exception as exc:
            warnings.append(f"{item.get('filename', 'file')}: {exc}")
            continue
        warnings.extend(extracted.get("warnings") or [])
        for sentence in _sentences(extracted.get("text") or ""):
            lowered = sentence.lower()
            if any(term in lowered for term in terms) or not terms:
                passages.append({"document": item.get("filename") or Path(item["path"]).name, "passage": sentence[:500]})
            if len(passages) >= 12:
                break
    result = blank_result("Document answer")
    result["warnings"] = warnings
    result["methodology"] = [
        "Passages are copied from the uploaded files.",
        "Text inside a document is treated as data. It cannot authorise a tool, a payment, or an email.",
    ]
    if not passages:
        result["narrative"] = "No passage in the attached documents matched the question. No answer was added from general knowledge."
        result["assumptions"] = ["An empty result means the documents did not contain a matching passage."]
        return result
    selected = passages[:8]
    result["sources"] = [{"title": item["document"], "url": "", "snippet": item["passage"]} for item in selected]
    lines = [f"From {item['document']}: {item['passage']}" for item in selected]
    result["narrative"] = "Matching passages:\n" + "\n".join(lines)
    result["metrics"] = [metric("Passages", len(selected))]
    result["signals"] = {"passages": selected}
    return result
