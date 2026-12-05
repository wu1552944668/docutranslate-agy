import io
import json
import zipfile

from docx import Document
import openpyxl
from pptx import Presentation

from docutranslate_agy.formats import export_document_bytes, parse_document
from docutranslate_agy.store import TranslationStore


def test_markdown_roundtrip_preserves_code_fence(tmp_path):
    md_src = b"# Title\n\nHello world.\n\n```python\nx = 1\n```\n\nGoodbye.\n"
    fmt, segs, _ = parse_document("demo.md", md_src)
    assert fmt == "md"
    assert [s.source_text for s in segs] == ["# Title", "Hello world.", "Goodbye."]

    store = TranslationStore(str(tmp_path))
    doc = store.import_document(
        source_path="demo.md",
        file_bytes=md_src,
        file_format=fmt,
        target_lang="中文",
        style_prompt="",
        segments=segs,
    )
    assert doc["total_segments"] == 3
    assert doc["pending_segments"] == 3

    # Save partial batch, then verify resume
    store.save_translations(doc["doc_id"], {"0": "# 标题", "1": "你好世界。"})
    batch = store.get_pending_batch(doc["doc_id"], limit=10)
    assert [s["seg_index"] for s in batch["segments"]] == [2]

    # Re-importing identical file reuses existing checkpoint!
    doc_resumed = store.import_document(
        source_path="demo.md",
        file_bytes=md_src,
        file_format=fmt,
        target_lang="中文",
        style_prompt="",
        segments=segs,
    )
    assert doc_resumed["reused_existing"] is True
    assert doc_resumed["done_segments"] == 2

    store.save_translations(doc["doc_id"], {"2": "再见。"})
    out_bytes, ext = export_document_bytes(
        file_format="md",
        source_bytes=md_src,
        segments=store.get_all_segments(doc["doc_id"]),
        mode="replace",
    )
    assert ext == ".md"
    out_text = out_bytes.decode("utf-8")
    assert "# 标题" in out_text
    assert "```python\nx = 1\n```" in out_text
    assert "再见。" in out_text


def test_docx_epub_xlsx_pptx_srt_json_and_bilingual_html():
    # DOCX
    d = Document()
    d.add_paragraph("First paragraph")
    buf = io.BytesIO()
    d.save(buf)
    fmt, segs, _ = parse_document("a.docx", buf.getvalue())
    assert fmt == "docx" and len(segs) == 1
    out, ext = export_document_bytes(
        file_format="docx",
        source_bytes=buf.getvalue(),
        segments=[{"seg_index": 0, "context_key": segs[0].context_key, "source_text": "First paragraph", "translated_text": "第一段"}],
        mode="bilingual",
    )
    assert ext == ".docx"
    d2 = Document(io.BytesIO(out))
    assert "First paragraph" in d2.paragraphs[0].text and "第一段" in d2.paragraphs[0].text

    # EPUB
    ebuf = io.BytesIO()
    with zipfile.ZipFile(ebuf, "w") as zf:
        zf.writestr("OEBPS/ch1.xhtml", "<html><body><p>Chapter One</p></body></html>")
    fmt, segs, _ = parse_document("book.epub", ebuf.getvalue())
    assert fmt == "epub" and len(segs) == 1
    out, ext = export_document_bytes(
        file_format="epub",
        source_bytes=ebuf.getvalue(),
        segments=[{"seg_index": 0, "context_key": segs[0].context_key, "source_text": "Chapter One", "translated_text": "第一章"}],
        mode="replace",
    )
    assert ext == ".epub"
    with zipfile.ZipFile(io.BytesIO(out), "r") as zf:
        assert "第一章" in zf.read("OEBPS/ch1.xhtml").decode("utf-8")

    # XLSX
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = "Hello Excel"
    ws["A2"] = "=SUM(1,2)"
    xbuf = io.BytesIO()
    wb.save(xbuf)
    fmt, segs, _ = parse_document("sheet.xlsx", xbuf.getvalue())
    assert fmt == "xlsx" and [s.source_text for s in segs] == ["Hello Excel"]

    # PPTX
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Slide Title"
    pbuf = io.BytesIO()
    prs.save(pbuf)
    fmt, segs, _ = parse_document("deck.pptx", pbuf.getvalue())
    assert fmt == "pptx" and any(s.source_text == "Slide Title" for s in segs)

    # SRT + JSON + Bilingual HTML
    srt_bytes = b"1\n00:00:01,000 --> 00:00:03,000\nHello subtitle\n"
    fmt, segs, _ = parse_document("sub.srt", srt_bytes)
    assert fmt == "srt" and segs[0].source_text == "Hello subtitle"

    json_bytes = json.dumps({"title": "Hello JSON", "count": 42}).encode("utf-8")
    fmt, segs, _ = parse_document("data.json", json_bytes)
    assert fmt == "json" and [s.source_text for s in segs] == ["Hello JSON"]

    html_bytes, ext = export_document_bytes(
        file_format="txt",
        source_bytes=b"Hello",
        segments=[{"seg_index": 0, "context_key": "block:0", "source_text": "Hello", "translated_text": "你好"}],
        mode="bilingual_html",
        title="Demo",
    )
    assert ext == ".html" and "你好" in html_bytes.decode("utf-8")
