"""Local MCP Server + SEP-1865 MCP App for DocuTranslate-AGY."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from mcp import types

try:
    from mcp.server.mcpserver import MCPServer as _McpServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as _McpServer

from docutranslate_agy.formats import SUPPORTED_FORMATS, export_document_bytes, parse_document
from docutranslate_agy.store import TranslationStore

APP_URI = "ui://docutranslate-agy/studio.html"

PANE_META: dict[str, Any] = {
    "ui": {"resourceUri": APP_URI},
    "com.google.antigravity/ui": {
        "entrypoints": [
            {"type": "aux_pane", "title": "DocuTranslate"},
            {"type": "global", "title": "DocuTranslate"},
        ]
    },
}

APP_ONLY_META: dict[str, Any] = {
    "ui": {"visibility": ["app"]},
}


def _resolve_data_dir() -> str:
    env_dir = os.environ.get("DOCUTRANSLATE_AGY_DATA_DIR", "").strip()
    if env_dir:
        return env_dir
    return os.path.join(tempfile.gettempdir(), "docutranslate_agy_data")


def _resolve_app_html_path() -> Path:
    env_path = os.environ.get("DOCUTRANSLATE_AGY_APP_HTML", "").strip()
    if env_path:
        return Path(env_path)
    plugin_root = os.environ.get("DOCUTRANSLATE_AGY_PLUGIN_ROOT", "").strip()
    if plugin_root:
        candidate = Path(plugin_root) / "ui" / "index.html"
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parents[2] / "ui" / "dist" / "index.html"


store = TranslationStore(_resolve_data_dir())
mcp = _McpServer("docutranslate-agy")


def _tool_result(summary_text: str, data: dict[str, Any]) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=summary_text)],
        structuredContent=data,
    )


def _build_studio_state(
    doc_id: str = "",
    filter_status: str = "all",
    page: int = 1,
    page_size: int = 40,
    search: str = "",
) -> dict[str, Any]:
    docs = store.list_documents()
    active_doc = None
    if doc_id:
        for d in docs:
            if d["doc_id"] == doc_id:
                active_doc = d
                break
    if active_doc is None and docs:
        active_doc = docs[0]

    segments_page: dict[str, Any] = {
        "page": 1,
        "page_size": page_size,
        "total_filtered": 0,
        "total_pages": 1,
        "items": [],
    }
    glossary: list[dict[str, str]] = []
    if active_doc is not None:
        segments_page = store.get_segments_page(
            active_doc["doc_id"],
            filter_status=filter_status,
            page=page,
            page_size=page_size,
            search=search,
        )
        glossary = store.get_glossary(active_doc["doc_id"])

    return {
        "documents": docs,
        "active_doc": active_doc,
        "segments_page": segments_page,
        "glossary": glossary,
        "supported_formats": sorted(SUPPORTED_FORMATS.keys()),
    }


def _do_import(file_path: str, target_lang: str, style_prompt: str) -> dict[str, Any]:
    path = os.path.abspath(os.path.expanduser(file_path.strip().strip('"').strip("'")))
    if not os.path.isfile(path):
        raise FileNotFoundError(f"File not found: {path}")
    with open(path, "rb") as f:
        data = f.read()
    fmt, segments, metadata = parse_document(path, data)
    if not segments:
        raise ValueError(f"No translatable text segments found in: {path}")
    return store.import_document(
        source_path=path,
        file_bytes=data,
        file_format=fmt,
        target_lang=target_lang.strip() or "中文",
        style_prompt=style_prompt.strip(),
        segments=segments,
        metadata=metadata,
    )


def _do_export(doc_id: str, mode: str = "replace", output_path: str = "") -> dict[str, Any]:
    doc = store.get_document_summary(doc_id)
    with open(doc["stored_source_path"], "rb") as f:
        source_bytes = f.read()
    segments = store.get_all_segments(doc_id)
    exported_bytes, ext = export_document_bytes(
        file_format=doc["file_format"],
        source_bytes=source_bytes,
        segments=segments,
        mode=mode,
        title=doc["title"],
    )

    if output_path.strip():
        out_path = os.path.abspath(os.path.expanduser(output_path.strip()))
    else:
        src_dir = os.path.dirname(doc["source_path"])
        if not src_dir or not os.path.isdir(src_dir):
            src_dir = os.path.join(store.data_dir, "exports")
        stem = os.path.splitext(doc["title"])[0]
        suffix = f"_{mode}" if mode != "replace" else "_translated"
        out_path = os.path.join(src_dir, f"{stem}{suffix}{ext}")

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(exported_bytes)

    return {
        "doc_id": doc_id,
        "mode": mode,
        "output_path": out_path,
        "bytes_written": len(exported_bytes),
        "done_segments": doc["done_segments"],
        "total_segments": doc["total_segments"],
    }


# --- UI Resource ---


@mcp.resource(
    APP_URI,
    name="DocuTranslate-AGY Studio",
    mime_type="text/html;profile=mcp-app",
    meta={"ui": {"prefersBorder": False}},
)
def studio_html() -> str:
    html_path = _resolve_app_html_path()
    if html_path.exists():
        return html_path.read_text(encoding="utf-8")
    return (
        "<!doctype html><html><body style='font-family:sans-serif;padding:24px'>"
        "<h3>DocuTranslate-AGY UI bundle not found</h3>"
        f"<p>Expected: {html_path}</p>"
        "<p>Run <code>npm run build</code> inside <code>ui/</code> and reinstall the plugin.</p>"
        "</body></html>"
    )


# --- Model-visible Tools ---


@mcp.tool(name="open_studio", title="DocuTranslate", meta=PANE_META)
def open_studio(doc_id: str = "") -> types.CallToolResult:
    """Open or refresh the DocuTranslate-AGY bilingual side-pane studio."""
    state = _build_studio_state(doc_id=doc_id)
    active = state["active_doc"]
    if active:
        msg = (
            f"Opened DocuTranslate studio for '{active['title']}' (doc_id={active['doc_id']}, "
            f"progress={active['done_segments']}/{active['total_segments']} {active['progress_pct']}%)."
        )
    else:
        msg = "Opened DocuTranslate studio. No documents imported yet."
    return _tool_result(msg, state)


@mcp.tool(name="import_document", title="Import Document for Translation")
def import_document(
    file_path: str,
    target_lang: str = "中文",
    style_prompt: str = "",
) -> types.CallToolResult:
    """Import a local document (.txt/.md/.srt/.ass/.json/.docx/.epub/.xlsx/.pptx) into SQLite with resume support."""
    summary = _do_import(file_path, target_lang, style_prompt)
    status = "resumed existing checkpoint" if summary["reused_existing"] else "imported new document"
    msg = (
        f"Successfully {status}: '{summary['title']}' (doc_id={summary['doc_id']}, "
        f"format={summary['file_format']}, target={summary['target_lang']}, "
        f"done={summary['done_segments']}/{summary['total_segments']}, pending={summary['pending_segments']})."
    )
    return _tool_result(msg, summary)


@mcp.tool(name="list_documents", title="List Translation Projects")
def list_documents() -> types.CallToolResult:
    """List all imported translation documents and their progress."""
    docs = store.list_documents()
    lines = [
        f"- {d['doc_id']} | {d['title']} ({d['file_format']} -> {d['target_lang']}) "
        f"{d['done_segments']}/{d['total_segments']} ({d['progress_pct']}%)"
        for d in docs
    ]
    msg = "\n".join(lines) if lines else "No translation documents found."
    return _tool_result(msg, {"documents": docs})


@mcp.tool(name="get_pending_batch", title="Get Next Untranslated Batch")
def get_pending_batch(doc_id: str, limit: int = 20, offset: int = 0) -> types.CallToolResult:
    """Fetch the next batch of pending segments along with matched glossary terms for direct translation."""
    batch = store.get_pending_batch(doc_id=doc_id, limit=limit, offset=offset)
    msg = json.dumps(batch, ensure_ascii=False, indent=2)
    return _tool_result(msg, batch)


@mcp.tool(name="save_translations", title="Save Translated Segments")
def save_translations(doc_id: str, translations: dict[str, str]) -> types.CallToolResult:
    """Persist translated segments as {seg_index_str: translated_text} into SQLite WAL checkpoint."""
    summary = store.save_translations(doc_id=doc_id, translations=translations, status="done")
    msg = (
        f"Saved {summary['saved_count']} segments for '{summary['title']}' (doc_id={doc_id}). "
        f"Progress: {summary['done_segments']}/{summary['total_segments']} ({summary['progress_pct']}%), "
        f"pending: {summary['pending_segments']}."
    )
    return _tool_result(msg, summary)


@mcp.tool(name="upsert_glossary", title="Add or Update Glossary Terms")
def upsert_glossary(doc_id: str, entries: dict[str, str]) -> types.CallToolResult:
    """Add or update glossary term pairs {source_term: target_term} for a document."""
    glossary = store.upsert_glossary(doc_id=doc_id, entries=entries)
    msg = f"Updated glossary for {doc_id}. Total terms: {len(glossary)}."
    return _tool_result(msg, {"doc_id": doc_id, "glossary": glossary})


@mcp.tool(name="export_document", title="Export Translated Document")
def export_document(
    doc_id: str,
    mode: str = "replace",
    output_path: str = "",
) -> types.CallToolResult:
    """Export the translated document. mode: 'replace' (target only), 'bilingual' (source+target), or 'bilingual_html'."""
    res = _do_export(doc_id=doc_id, mode=mode, output_path=output_path)
    msg = (
        f"Exported ({res['mode']}) to {res['output_path']} "
        f"({res['bytes_written']} bytes, {res['done_segments']}/{res['total_segments']} translated)."
    )
    return _tool_result(msg, res)


# --- App-Only Tools (Side-Pane UI direct actions, hidden from model) ---


@mcp.tool(name="app_get_state", meta=APP_ONLY_META)
def app_get_state(
    doc_id: str = "",
    filter_status: str = "all",
    page: int = 1,
    page_size: int = 40,
    search: str = "",
) -> types.CallToolResult:
    state = _build_studio_state(
        doc_id=doc_id,
        filter_status=filter_status,
        page=page,
        page_size=page_size,
        search=search,
    )
    return _tool_result("ok", state)


@mcp.tool(name="app_import_document", meta=APP_ONLY_META)
def app_import_document(
    file_path: str,
    target_lang: str = "中文",
    style_prompt: str = "",
) -> types.CallToolResult:
    summary = _do_import(file_path, target_lang, style_prompt)
    state = _build_studio_state(doc_id=summary["doc_id"])
    state["imported"] = summary
    return _tool_result("ok", state)


@mcp.tool(name="app_update_segment", meta=APP_ONLY_META)
def app_update_segment(doc_id: str, seg_index: int, translated_text: str) -> types.CallToolResult:
    summary = store.save_translations(
        doc_id=doc_id, translations={seg_index: translated_text}, status="edited"
    )
    return _tool_result("ok", summary)


@mcp.tool(name="app_reset_segment", meta=APP_ONLY_META)
def app_reset_segment(doc_id: str, seg_index: int) -> types.CallToolResult:
    summary = store.reset_segment(doc_id=doc_id, seg_index=seg_index)
    return _tool_result("ok", summary)


@mcp.tool(name="app_upsert_glossary", meta=APP_ONLY_META)
def app_upsert_glossary(doc_id: str, src: str, dst: str, note: str = "") -> types.CallToolResult:
    glossary = store.upsert_glossary(doc_id=doc_id, entries={src: dst}, note=note)
    return _tool_result("ok", {"doc_id": doc_id, "glossary": glossary})


@mcp.tool(name="app_delete_glossary", meta=APP_ONLY_META)
def app_delete_glossary(doc_id: str, src: str) -> types.CallToolResult:
    glossary = store.delete_glossary_term(doc_id=doc_id, src=src)
    return _tool_result("ok", {"doc_id": doc_id, "glossary": glossary})


@mcp.tool(name="app_export_document", meta=APP_ONLY_META)
def app_export_document(
    doc_id: str,
    mode: str = "replace",
    output_path: str = "",
) -> types.CallToolResult:
    res = _do_export(doc_id=doc_id, mode=mode, output_path=output_path)
    return _tool_result("ok", res)


@mcp.tool(name="app_delete_document", meta=APP_ONLY_META)
def app_delete_document(doc_id: str) -> types.CallToolResult:
    store.delete_document(doc_id)
    state = _build_studio_state()
    return _tool_result("ok", state)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
