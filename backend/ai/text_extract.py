"""Read PDF, DOCX and TXT files into units that keep their page / paragraph / line reference."""
from pathlib import Path

from .errors import ProcessingError

MIN_NATIVE_CHARS = 25  # a PDF page with less text than this is treated as a scan and sent to OCR
INSTALL_HINT = "Run: pip install -r requirements.txt"


def read_units(path: Path, filename: str, ocr=None) -> tuple[list[dict], str]:
    """Return (units, full_text). Each unit is {"ref": "<file> p.3", "text": "..."}.

    `ocr` is an optional callable taking a numpy RGB image and returning text.
    """
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        return _read_pdf(path, filename, ocr)
    if ext == ".docx":
        return _read_docx(path, filename)
    if ext == ".txt":
        return _read_txt(path, filename)
    raise ProcessingError(f"Unsupported document type: {ext}")


def _read_pdf(path: Path, name: str, ocr) -> tuple[list[dict], str]:
    try:
        import fitz  # PyMuPDF
    except ImportError:
        raise ProcessingError("PyMuPDF is not installed. " + INSTALL_HINT)
    try:
        doc = fitz.open(path)
    except Exception:
        raise ProcessingError("The PDF could not be opened. It may be corrupted.")
    units, parts = [], []
    with doc:
        if doc.needs_pass:
            raise ProcessingError("The PDF is password-protected and cannot be read.")
        for number, page in enumerate(doc, start=1):
            text = page.get_text("text").strip()
            used_ocr = False
            if len(text) < MIN_NATIVE_CHARS and ocr is not None:
                text = _ocr_page(page, ocr).strip()
                used_ocr = True
            if text:
                units.append({"ref": f"{name} p.{number}", "text": text})
                parts.append(f"[Page {number}{' - OCR' if used_ocr else ''}]\n{text}")
    return units, "\n\n".join(parts)


def _ocr_page(page, ocr) -> str:
    import numpy as np

    pix = page.get_pixmap(dpi=200, alpha=False)
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    if pix.n == 1:
        arr = arr[:, :, 0]
    return ocr(arr)


def _read_docx(path: Path, name: str) -> tuple[list[dict], str]:
    try:
        import docx
    except ImportError:
        raise ProcessingError("python-docx is not installed. " + INSTALL_HINT)
    try:
        document = docx.Document(str(path))
    except Exception:
        raise ProcessingError("The Word document could not be opened. It may be corrupted.")
    units, parts, n = [], [], 0
    for para in document.paragraphs:
        text = para.text.strip()
        if text:
            n += 1
            units.append({"ref": f"{name} para {n}", "text": text})
            parts.append(text)
    for t_index, table in enumerate(document.tables, start=1):
        for r_index, row in enumerate(table.rows, start=1):
            cells = []
            for cell in row.cells:
                value = cell.text.strip()
                if value and (not cells or cells[-1] != value):  # merged cells repeat their text
                    cells.append(value)
            if cells:
                text = " | ".join(cells)
                units.append({"ref": f"{name} table {t_index} row {r_index}", "text": text})
                parts.append(text)
    return units, "\n\n".join(parts)


def _read_txt(path: Path, name: str) -> tuple[list[dict], str]:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            content = raw.decode(encoding)
            break
        except UnicodeError:
            continue
    else:
        content = raw.decode("latin-1")
    units = []
    for line_no, line in enumerate(content.splitlines(), start=1):
        text = line.strip()
        if text:
            units.append({"ref": f"{name} line {line_no}", "text": text})
    return units, content
