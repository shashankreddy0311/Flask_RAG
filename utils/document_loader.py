import os
import subprocess
from bs4 import BeautifulSoup
from langchain_community.document_loaders import PyPDFLoader, TextLoader
from langchain_core.documents import Document

from docx import Document as DocxReader
from pptx import Presentation
from openpyxl import load_workbook


# -------------------------------------------------------------
# CLEAN TEXT
# -------------------------------------------------------------
def clean_text(t):
    if not t:
        return ""
    t = t.replace("\x00", "").replace("\r", "\n")
    return "\n".join(line.strip() for line in t.split("\n")).strip()


# -------------------------------------------------------------
# LOAD HTML
# -------------------------------------------------------------
def load_html(path):
    with open(path, "r", encoding="utf-8") as f:
        soup = BeautifulSoup(f.read(), "html.parser")
    text = clean_text(soup.get_text(separator="\n"))
    return [Document(page_content=text, metadata={"source": path, "type": "html"})]


# -------------------------------------------------------------
# LOAD .DOC (Windows-Safe, No Textract)
# 1) Try antiword
# 2) If not installed → Use MS Word COM to convert .doc → .docx → extract via docx2txt
# -------------------------------------------------------------
def load_doc_file(path):
    text = ""

    # 1) Try antiword first
    try:
        output = subprocess.check_output(["antiword", path], stderr=subprocess.STDOUT)
        text = output.decode("utf-8", errors="ignore").strip()
    except:
        pass

    # 2) If antiword not installed or fails → use Windows Word COM
    if not text.strip():
        try:
            import tempfile
            from win32com import client as win_client
            import docx2txt

            # Convert .doc → .docx
            word = win_client.Dispatch("Word.Application")
            doc = word.Documents.Open(path)
            temp_docx = tempfile.mktemp(suffix=".docx")
            doc.SaveAs(temp_docx, FileFormat=16)
            doc.Close()
            word.Quit()

            # Extract text from converted docx
            text = docx2txt.process(temp_docx)

        except Exception as e:
            raise ValueError(
                f"❌ Cannot read .doc file: {path}\n"
                f"Ensure Antiword OR Microsoft Word is installed.\n"
                f"Error: {str(e)}"
            )

    cleaned = clean_text(text)
    return [
        Document(
            page_content=cleaned,
            metadata={"source": path, "type": "doc"}
        )
    ]


# -------------------------------------------------------------
# LOAD DOCX
# -------------------------------------------------------------
def load_docx(path):
    doc = DocxReader(path)
    parts = []

    # paragraphs
    for p in doc.paragraphs:
        if p.text.strip():
            parts.append(p.text.strip())

    # tables
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))

    text = clean_text("\n".join(parts))
    return [
        Document(
            page_content=text,
            metadata={"source": path, "type": "docx"}
        )
    ]


# -------------------------------------------------------------
# LOAD PPTX
# -------------------------------------------------------------
def load_pptx(path):
    prs = Presentation(path)
    text_parts = []

    for slide in prs.slides:
        for shape in slide.shapes:
            if hasattr(shape, "text") and shape.text.strip():
                text_parts.append(shape.text.strip())

    full_text = clean_text("\n".join(text_parts))
    return [
        Document(
            page_content=full_text,
            metadata={"source": path, "type": "pptx"}
        )
    ]


# -------------------------------------------------------------
# LOAD XLSX
# -------------------------------------------------------------
def load_xlsx(path):
    wb = load_workbook(path, data_only=True)
    text_parts = []

    for sheet in wb.sheetnames:
        ws = wb[sheet]
        for row in ws.iter_rows(values_only=True):
            row_text = " | ".join([str(cell) for cell in row if cell is not None])
            if row_text.strip():
                text_parts.append(row_text)

    full_text = clean_text("\n".join(text_parts))
    return [
        Document(
            page_content=full_text,
            metadata={"source": path, "type": "xlsx"}
        )
    ]


# -------------------------------------------------------------
# LOAD MAIN ENTRY POINT
# -------------------------------------------------------------
def load_document(file_path):
    ext = os.path.splitext(file_path)[1].lower()

    # PDF
    if ext == ".pdf":
        loader = PyPDFLoader(file_path)
        docs = loader.load()
        for i, d in enumerate(docs):
            d.page_content = clean_text(d.page_content)
            d.metadata = {"page": i + 1, "source": file_path, "type": "pdf"}
        return docs

    # TXT
    elif ext == ".txt":
        loader = TextLoader(file_path, encoding="utf-8")
        docs = loader.load()
        for d in docs:
            d.page_content = clean_text(d.page_content)
            d.metadata = {"source": file_path, "type": "text"}
        return docs

    # DOCX
    elif ext == ".docx":
        return load_docx(file_path)

    # DOC (old MS Word)
    elif ext == ".doc":
        return load_doc_file(file_path)

    # PPTX
    elif ext == ".pptx":
        return load_pptx(file_path)

    # XLSX
    elif ext == ".xlsx":
        return load_xlsx(file_path)

    # HTML
    elif ext == ".html":
        return load_html(file_path)

    # Unsupported
    else:
        raise ValueError(f"❌ Unsupported file type: {ext}")
