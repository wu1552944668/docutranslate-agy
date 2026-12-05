"""Multi-format document parsers and lossless exporters for DocuTranslate-AGY.

Supported formats:
  .txt, .md/.markdown, .srt, .ass/.ssa, .json, .docx, .epub, .xlsx, .pptx
Plus universal side-by-side bilingual HTML export for any imported document.
"""

from __future__ import annotations

import html
import io
import json
import os
import re
import zipfile
from typing import Any

from bs4 import BeautifulSoup, NavigableString
from charset_normalizer import from_bytes

from docutranslate_agy.store import ExtractedSegment

SUPPORTED_FORMATS = {
    ".txt": "txt",
    ".md": "md",
    ".markdown": "md",
    ".srt": "srt",
    ".ass": "ass",
    ".ssa": "ass",
    ".json": "json",
    ".docx": "docx",
    ".epub": "epub",
    ".xlsx": "xlsx",
    ".pptx": "pptx",
}

_EPUB_BLOCK_TAGS = ("p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote", "figcaption", "dt", "dd")


def detect_format(file_path: str) -> str:
    ext = os.path.splitext(file_path)[1].lower()
    if ext not in SUPPORTED_FORMATS:
        supported = ", ".join(sorted(SUPPORTED_FORMATS.keys()))
        raise ValueError(f"Unsupported file format '{ext}'. Supported: {supported}")
    return SUPPORTED_FORMATS[ext]


def _decode_text(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        best = from_bytes(data).best()
        if best is not None:
            return str(best)
        return data.decode("utf-8", errors="replace")


def _apply_mode(source: str, translated: str, mode: str, sep: str = "\n") -> str:
    if not translated:
        return source
    if mode == "bilingual":
        return f"{source}{sep}{translated}"
    return translated


def parse_document(file_path: str, data: bytes) -> tuple[str, list[ExtractedSegment], dict[str, Any]]:
    fmt = detect_format(file_path)
    if fmt == "txt":
        return fmt, _parse_txt(data), {}
    if fmt == "md":
        return fmt, _parse_md(data), {}
    if fmt == "srt":
        return fmt, _parse_srt(data), {}
    if fmt == "ass":
        return fmt, _parse_ass(data), {}
    if fmt == "json":
        return fmt, _parse_json(data), {}
    if fmt == "docx":
        return fmt, _parse_docx(data), {}
    if fmt == "epub":
        return fmt, _parse_epub(data), {}
    if fmt == "xlsx":
        return fmt, _parse_xlsx(data), {}
    if fmt == "pptx":
        return fmt, _parse_pptx(data), {}
    raise ValueError(f"Unsupported format: {fmt}")


# --- Parsers ---


def _parse_txt(data: bytes) -> list[ExtractedSegment]:
    text = _decode_text(data).replace("\r\n", "\n")
    blocks = re.split(r"(\n\s*\n)", text)
    segments: list[ExtractedSegment] = []
    idx = 0
    for pos, block in enumerate(blocks):
        if block.strip():
            segments.append(ExtractedSegment(seg_index=idx, source_text=block, context_key=f"block:{pos}"))
            idx += 1
    return segments


def _parse_md(data: bytes) -> list[ExtractedSegment]:
    text = _decode_text(data).replace("\r\n", "\n")
    lines = text.split("\n")
    segments: list[ExtractedSegment] = []
    idx = 0
    in_fence = False
    buf: list[str] = []
    buf_start = 0

    def flush() -> None:
        nonlocal idx, buf
        if buf:
            chunk = "\n".join(buf)
            if chunk.strip():
                segments.append(
                    ExtractedSegment(seg_index=idx, source_text=chunk, context_key=f"md:{buf_start}")
                )
                idx += 1
            buf = []

    for line_no, line in enumerate(lines):
        stripped = line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            flush()
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if not line.strip():
            flush()
        else:
            if not buf:
                buf_start = line_no
            buf.append(line)
    flush()
    return segments


def _parse_srt(data: bytes) -> list[ExtractedSegment]:
    import srt

    text = _decode_text(data)
    subs = list(srt.parse(text))
    return [
        ExtractedSegment(
            seg_index=i,
            source_text=sub.content,
            context_key=f"srt:{sub.index}:{sub.start}",
        )
        for i, sub in enumerate(subs)
        if sub.content.strip()
    ]


def _parse_ass(data: bytes) -> list[ExtractedSegment]:
    import pysubs2

    text = _decode_text(data)
    subs = pysubs2.SSAFile.from_string(text)
    segments: list[ExtractedSegment] = []
    for i, ev in enumerate(subs.events):
        if not ev.is_comment and ev.text.strip():
            segments.append(
                ExtractedSegment(seg_index=len(segments), source_text=ev.text, context_key=f"ass:{i}")
            )
    return segments


def _parse_json(data: bytes) -> list[ExtractedSegment]:
    obj = json.loads(_decode_text(data))
    segments: list[ExtractedSegment] = []

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{path}.{k}" if path else str(k))
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")
        elif isinstance(node, str) and node.strip():
            segments.append(
                ExtractedSegment(seg_index=len(segments), source_text=node, context_key=path)
            )

    walk(obj, "")
    return segments


def _parse_docx(data: bytes) -> list[ExtractedSegment]:
    from docx import Document

    doc = Document(io.BytesIO(data))
    segments: list[ExtractedSegment] = []

    for i, p in enumerate(doc.paragraphs):
        if p.text.strip():
            segments.append(
                ExtractedSegment(seg_index=len(segments), source_text=p.text, context_key=f"p:{i}")
            )
    for ti, table in enumerate(doc.tables):
        for ri, row in enumerate(table.rows):
            for ci, cell in enumerate(row.cells):
                for pi, p in enumerate(cell.paragraphs):
                    if p.text.strip():
                        segments.append(
                            ExtractedSegment(
                                seg_index=len(segments),
                                source_text=p.text,
                                context_key=f"t:{ti}:{ri}:{ci}:{pi}",
                            )
                        )
    return segments


def _parse_epub(data: bytes) -> list[ExtractedSegment]:
    segments: list[ExtractedSegment] = []
    with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
        xhtml_names = [
            name for name in zf.namelist()
            if name.lower().endswith((".xhtml", ".html", ".htm"))
        ]
        for name in xhtml_names:
            raw = zf.read(name)
            soup = BeautifulSoup(raw, "lxml")
            block_idx = 0
            for tag in soup.find_all(_EPUB_BLOCK_TAGS):
                # Skip nested block containers to avoid duplicate extraction
                if tag.find(_EPUB_BLOCK_TAGS):
                    continue
                txt = tag.get_text("", strip=False)
                if txt.strip():
                    segments.append(
                        ExtractedSegment(
                            seg_index=len(segments),
                            source_text=txt,
                            context_key=f"epub:{name}#{block_idx}",
                        )
                    )
                    block_idx += 1
    return segments


def _parse_xlsx(data: bytes) -> list[ExtractedSegment]:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data))
    segments: list[ExtractedSegment] = []
    for sheet in wb.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and cell.value.strip() and not cell.value.startswith("="):
                    segments.append(
                        ExtractedSegment(
                            seg_index=len(segments),
                            source_text=cell.value,
                            context_key=f"xlsx:{sheet.title}!{cell.coordinate}",
                        )
                    )
    return segments


def _parse_pptx(data: bytes) -> list[ExtractedSegment]:
    from pptx import Presentation

    prs = Presentation(io.BytesIO(data))
    segments: list[ExtractedSegment] = []
    for si, slide in enumerate(prs.slides):
        for shi, shape in enumerate(slide.shapes):
            if shape.has_text_frame:
                for pi, p in enumerate(shape.text_frame.paragraphs):
                    if p.text.strip():
                        segments.append(
                            ExtractedSegment(
                                seg_index=len(segments),
                                source_text=p.text,
                                context_key=f"pptx:{si}:{shi}:p:{pi}",
                            )
                        )
            if shape.has_table:
                for ri, row in enumerate(shape.table.rows):
                    for ci, cell in enumerate(row.cells):
                        for pi, p in enumerate(cell.text_frame.paragraphs):
                            if p.text.strip():
                                segments.append(
                                    ExtractedSegment(
                                        seg_index=len(segments),
                                        source_text=p.text,
                                        context_key=f"pptx:{si}:{shi}:t:{ri}:{ci}:{pi}",
                                    )
                                )
    return segments


# --- Exporters ---


def export_document_bytes(
    *,
    file_format: str,
    source_bytes: bytes,
    segments: list[dict[str, Any]],
    mode: str = "replace",
    title: str = "Translated Document",
) -> tuple[bytes, str]:
    """Return (exported_bytes, suggested_extension)."""
    if mode == "bilingual_html":
        return _export_bilingual_html(title, segments), ".html"

    trans_by_idx = {int(s["seg_index"]): s["translated_text"] for s in segments}
    trans_by_key = {s["context_key"]: s["translated_text"] for s in segments}

    if file_format == "txt":
        return _export_txt(source_bytes, trans_by_idx, mode), ".txt"
    if file_format == "md":
        return _export_md(source_bytes, trans_by_idx, mode), ".md"
    if file_format == "srt":
        return _export_srt(source_bytes, trans_by_idx, mode), ".srt"
    if file_format == "ass":
        return _export_ass(source_bytes, trans_by_key, mode), ".ass"
    if file_format == "json":
        return _export_json(source_bytes, trans_by_key, mode), ".json"
    if file_format == "docx":
        return _export_docx(source_bytes, trans_by_key, mode), ".docx"
    if file_format == "epub":
        return _export_epub(source_bytes, trans_by_key, mode), ".epub"
    if file_format == "xlsx":
        return _export_xlsx(source_bytes, trans_by_key, mode), ".xlsx"
    if file_format == "pptx":
        return _export_pptx(source_bytes, trans_by_key, mode), ".pptx"
    raise ValueError(f"Unsupported export format: {file_format}")


def _export_txt(data: bytes, trans_by_idx: dict[int, str], mode: str) -> bytes:
    text = _decode_text(data).replace("\r\n", "\n")
    blocks = re.split(r"(\n\s*\n)", text)
    out: list[str] = []
    idx = 0
    for block in blocks:
        if block.strip():
            out.append(_apply_mode(block, trans_by_idx.get(idx, ""), mode, sep="\n"))
            idx += 1
        else:
            out.append(block)
    return "".join(out).encode("utf-8")


def _export_md(data: bytes, trans_by_idx: dict[int, str], mode: str) -> bytes:
    text = _decode_text(data).replace("\r\n", "\n")
    lines = text.split("\n")
    out_lines: list[str] = []
    idx = 0
    in_fence = False
    buf: list[str] = []

    def flush() -> None:
        nonlocal idx, buf
        if buf:
            chunk = "\n".join(buf)
            if chunk.strip():
                out_lines.append(_apply_mode(chunk, trans_by_idx.get(idx, ""), mode, sep="\n\n"))
                idx += 1
            else:
                out_lines.append(chunk)
            buf = []

    for line in lines:
        stripped = line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            flush()
            in_fence = not in_fence
            out_lines.append(line)
            continue
        if in_fence:
            out_lines.append(line)
            continue
        if not line.strip():
            flush()
            out_lines.append(line)
        else:
            buf.append(line)
    flush()
    return "\n".join(out_lines).encode("utf-8")


def _export_srt(data: bytes, trans_by_idx: dict[int, str], mode: str) -> bytes:
    import srt

    subs = list(srt.parse(_decode_text(data)))
    idx = 0
    for sub in subs:
        if sub.content.strip():
            sub.content = _apply_mode(sub.content, trans_by_idx.get(idx, ""), mode, sep="\n")
            idx += 1
    return srt.compose(subs).encode("utf-8")


def _export_ass(data: bytes, trans_by_key: dict[str, str], mode: str) -> bytes:
    import pysubs2

    subs = pysubs2.SSAFile.from_string(_decode_text(data))
    for i, ev in enumerate(subs.events):
        key = f"ass:{i}"
        if key in trans_by_key:
            ev.text = _apply_mode(ev.text, trans_by_key[key], mode, sep="\\N")
    return subs.to_string("ass").encode("utf-8")


def _export_json(data: bytes, trans_by_key: dict[str, str], mode: str) -> bytes:
    obj = json.loads(_decode_text(data))

    def replace(node: Any, path: str) -> Any:
        if isinstance(node, dict):
            return {k: replace(v, f"{path}.{k}" if path else str(k)) for k, v in node.items()}
        if isinstance(node, list):
            return [replace(v, f"{path}[{i}]") for i, v in enumerate(node)]
        if isinstance(node, str) and path in trans_by_key:
            return _apply_mode(node, trans_by_key[path], mode, sep="\n")
        return node

    out = replace(obj, "")
    return json.dumps(out, ensure_ascii=False, indent=2).encode("utf-8")


def _export_docx(data: bytes, trans_by_key: dict[str, str], mode: str) -> bytes:
    from docx import Document

    doc = Document(io.BytesIO(data))
    for i, p in enumerate(doc.paragraphs):
        key = f"p:{i}"
        if key in trans_by_key and trans_by_key[key]:
            p.text = _apply_mode(p.text, trans_by_key[key], mode, sep="\n")
    for ti, table in enumerate(doc.tables):
        for ri, row in enumerate(table.rows):
            for ci, cell in enumerate(row.cells):
                for pi, p in enumerate(cell.paragraphs):
                    key = f"t:{ti}:{ri}:{ci}:{pi}"
                    if key in trans_by_key and trans_by_key[key]:
                        p.text = _apply_mode(p.text, trans_by_key[key], mode, sep="\n")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _export_epub(data: bytes, trans_by_key: dict[str, str], mode: str) -> bytes:
    out_buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data), "r") as zin, zipfile.ZipFile(out_buf, "w") as zout:
        for item in zin.infolist():
            raw = zin.read(item.filename)
            if item.filename.lower().endswith((".xhtml", ".html", ".htm")):
                soup = BeautifulSoup(raw, "lxml")
                block_idx = 0
                for tag in soup.find_all(_EPUB_BLOCK_TAGS):
                    if tag.find(_EPUB_BLOCK_TAGS):
                        continue
                    txt = tag.get_text("", strip=False)
                    if txt.strip():
                        key = f"epub:{item.filename}#{block_idx}"
                        translated = trans_by_key.get(key, "")
                        if translated:
                            if mode == "bilingual":
                                new_tag = soup.new_tag(tag.name)
                                new_tag.string = translated
                                new_tag["class"] = "docutranslate-zh"
                                tag.insert_after(new_tag)
                            else:
                                tag.clear()
                                tag.append(NavigableString(translated))
                        block_idx += 1
                raw = str(soup).encode("utf-8")
            zout.writestr(item, raw)
    return out_buf.getvalue()


def _export_xlsx(data: bytes, trans_by_key: dict[str, str], mode: str) -> bytes:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data))
    for sheet in wb.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                key = f"xlsx:{sheet.title}!{cell.coordinate}"
                if key in trans_by_key and trans_by_key[key]:
                    cell.value = _apply_mode(str(cell.value), trans_by_key[key], mode, sep="\n")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _export_pptx(data: bytes, trans_by_key: dict[str, str], mode: str) -> bytes:
    from pptx import Presentation

    prs = Presentation(io.BytesIO(data))
    for si, slide in enumerate(prs.slides):
        for shi, shape in enumerate(slide.shapes):
            if shape.has_text_frame:
                for pi, p in enumerate(shape.text_frame.paragraphs):
                    key = f"pptx:{si}:{shi}:p:{pi}"
                    if key in trans_by_key and trans_by_key[key]:
                        p.text = _apply_mode(p.text, trans_by_key[key], mode, sep="\n")
            if shape.has_table:
                for ri, row in enumerate(shape.table.rows):
                    for ci, cell in enumerate(row.cells):
                        for pi, p in enumerate(cell.text_frame.paragraphs):
                            key = f"pptx:{si}:{shi}:t:{ri}:{ci}:{pi}"
                            if key in trans_by_key and trans_by_key[key]:
                                p.text = _apply_mode(p.text, trans_by_key[key], mode, sep="\n")
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def _export_bilingual_html(title: str, segments: list[dict[str, Any]]) -> bytes:
    rows_html: list[str] = []
    for s in segments:
        src = html.escape(s["source_text"]).replace("\n", "<br>")
        dst = html.escape(s["translated_text"] or "（未翻译）").replace("\n", "<br>")
        rows_html.append(
            f"<tr><td class='idx'>#{s['seg_index'] + 1}</td>"
            f"<td class='src'>{src}</td><td class='dst'>{dst}</td></tr>"
        )
    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{html.escape(title)} - 双语对照</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; margin: 24px auto; max-width: 1120px; padding: 0 20px; color: #1f2328; background: #faf9f5; line-height: 1.7; }}
  h1 {{ font-size: 20px; margin-bottom: 16px; }}
  table {{ width: 100%; border-collapse: collapse; background: #fff; box-shadow: 0 1px 4px rgba(0,0,0,0.06); }}
  th, td {{ border: 1px solid #e5e7eb; padding: 12px 14px; vertical-align: top; }}
  th {{ background: #f3f4f6; text-align: left; font-size: 13px; }}
  td.idx {{ width: 52px; color: #6b7280; font-size: 12px; text-align: center; }}
  td.src, td.dst {{ width: 47%; word-break: break-word; }}
  td.dst {{ background: #fcfcfa; }}
</style>
</head>
<body>
<h1>{html.escape(title)} — 双语对照</h1>
<table>
  <thead><tr><th>#</th><th>原文</th><th>译文</th></tr></thead>
  <tbody>{"".join(rows_html)}</tbody>
</table>
</body>
</html>"""
    return doc.encode("utf-8")
