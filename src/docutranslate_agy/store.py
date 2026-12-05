"""SQLite WAL persistence layer for DocuTranslate-AGY."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class ExtractedSegment:
    seg_index: int
    source_text: str
    context_key: str = ""


class TranslationStore:
    def __init__(self, data_dir: str) -> None:
        self.data_dir = os.path.abspath(data_dir)
        os.makedirs(self.data_dir, exist_ok=True)
        self.sources_dir = os.path.join(self.data_dir, "sources")
        os.makedirs(self.sources_dir, exist_ok=True)
        self.db_path = os.path.join(self.data_dir, "docutranslate_agy.db")
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    doc_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    source_path TEXT NOT NULL,
                    stored_source_path TEXT NOT NULL,
                    file_format TEXT NOT NULL,
                    target_lang TEXT NOT NULL,
                    style_prompt TEXT NOT NULL DEFAULT '',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS segments (
                    doc_id TEXT NOT NULL,
                    seg_index INTEGER NOT NULL,
                    source_text TEXT NOT NULL,
                    translated_text TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    context_key TEXT NOT NULL DEFAULT '',
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (doc_id, seg_index),
                    FOREIGN KEY (doc_id) REFERENCES documents(doc_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_segments_doc_status
                    ON segments(doc_id, status, seg_index);

                CREATE TABLE IF NOT EXISTS glossary (
                    doc_id TEXT NOT NULL,
                    src TEXT NOT NULL,
                    dst TEXT NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (doc_id, src),
                    FOREIGN KEY (doc_id) REFERENCES documents(doc_id) ON DELETE CASCADE
                );
                """
            )

    @staticmethod
    def compute_doc_id(file_bytes: bytes, target_lang: str, style_prompt: str) -> str:
        h = hashlib.sha256()
        h.update(file_bytes)
        h.update(b"\x00")
        h.update(target_lang.strip().encode("utf-8"))
        h.update(b"\x00")
        h.update(style_prompt.strip().encode("utf-8"))
        return h.hexdigest()[:16]

    def import_document(
        self,
        *,
        source_path: str,
        file_bytes: bytes,
        file_format: str,
        target_lang: str,
        style_prompt: str,
        segments: list[ExtractedSegment],
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        doc_id = self.compute_doc_id(file_bytes, target_lang, style_prompt)
        now = time.time()
        title = os.path.basename(source_path)
        stored_name = f"{doc_id}{os.path.splitext(title)[1].lower()}"
        stored_source_path = os.path.join(self.sources_dir, stored_name)

        with open(stored_source_path, "wb") as f:
            f.write(file_bytes)

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT doc_id FROM documents WHERE doc_id = ?", (doc_id,)
            ).fetchone()

            if existing:
                # Resuming an existing document with identical content/lang/style
                conn.execute(
                    "UPDATE documents SET source_path = ?, updated_at = ? WHERE doc_id = ?",
                    (source_path, now, doc_id),
                )
                reused = True
            else:
                reused = False
                conn.execute(
                    """
                    INSERT INTO documents (
                        doc_id, title, source_path, stored_source_path,
                        file_format, target_lang, style_prompt, metadata_json,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        doc_id,
                        title,
                        source_path,
                        stored_source_path,
                        file_format,
                        target_lang,
                        style_prompt,
                        json.dumps(metadata or {}, ensure_ascii=False),
                        now,
                        now,
                    ),
                )
                conn.executemany(
                    """
                    INSERT INTO segments (
                        doc_id, seg_index, source_text, translated_text,
                        status, context_key, updated_at
                    ) VALUES (?, ?, ?, '', 'pending', ?, ?)
                    """,
                    [
                        (doc_id, seg.seg_index, seg.source_text, seg.context_key, now)
                        for seg in segments
                    ],
                )

        summary = self.get_document_summary(doc_id)
        summary["reused_existing"] = reused
        return summary

    def list_documents(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    d.*,
                    COUNT(s.seg_index) AS total_segments,
                    SUM(CASE WHEN s.status IN ('done', 'edited') THEN 1 ELSE 0 END) AS done_segments,
                    SUM(CASE WHEN s.status = 'edited' THEN 1 ELSE 0 END) AS edited_segments
                FROM documents d
                LEFT JOIN segments s ON d.doc_id = s.doc_id
                GROUP BY d.doc_id
                ORDER BY d.updated_at DESC
                """
            ).fetchall()
        result: list[dict[str, Any]] = []
        for r in rows:
            total = int(r["total_segments"] or 0)
            done = int(r["done_segments"] or 0)
            result.append(
                {
                    "doc_id": r["doc_id"],
                    "title": r["title"],
                    "source_path": r["source_path"],
                    "stored_source_path": r["stored_source_path"],
                    "file_format": r["file_format"],
                    "target_lang": r["target_lang"],
                    "style_prompt": r["style_prompt"],
                    "total_segments": total,
                    "done_segments": done,
                    "edited_segments": int(r["edited_segments"] or 0),
                    "pending_segments": max(0, total - done),
                    "progress_pct": round((done / total) * 100, 1) if total else 100.0,
                    "created_at": r["created_at"],
                    "updated_at": r["updated_at"],
                }
            )
        return result

    def get_document_summary(self, doc_id: str) -> dict[str, Any]:
        docs = [d for d in self.list_documents() if d["doc_id"] == doc_id]
        if not docs:
            raise KeyError(f"Document not found: {doc_id}")
        doc = docs[0]
        with self._connect() as conn:
            row = conn.execute(
                "SELECT metadata_json FROM documents WHERE doc_id = ?", (doc_id,)
            ).fetchone()
            doc["metadata"] = json.loads(row["metadata_json"]) if row else {}
        return doc

    def get_pending_batch(
        self, doc_id: str, limit: int = 20, offset: int = 0
    ) -> dict[str, Any]:
        doc = self.get_document_summary(doc_id)
        limit = max(1, min(limit, 100))
        offset = max(0, offset)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT seg_index, source_text, context_key
                FROM segments
                WHERE doc_id = ? AND status = 'pending'
                ORDER BY seg_index ASC
                LIMIT ? OFFSET ?
                """,
                (doc_id, limit, offset),
            ).fetchall()
            glossary_rows = conn.execute(
                "SELECT src, dst, note FROM glossary WHERE doc_id = ? ORDER BY src ASC",
                (doc_id,),
            ).fetchall()

        segments = [
            {
                "seg_index": int(r["seg_index"]),
                "source_text": r["source_text"],
                "context_key": r["context_key"],
            }
            for r in rows
        ]
        # Filter glossary to terms relevant to this batch (or all if <= 50)
        batch_text = "\n".join(s["source_text"] for s in segments).lower()
        all_glossary = [
            {"src": r["src"], "dst": r["dst"], "note": r["note"]} for r in glossary_rows
        ]
        if len(all_glossary) <= 50:
            matched_glossary = all_glossary
        else:
            matched_glossary = [g for g in all_glossary if g["src"].lower() in batch_text]

        return {
            "doc_id": doc_id,
            "title": doc["title"],
            "file_format": doc["file_format"],
            "target_lang": doc["target_lang"],
            "style_prompt": doc["style_prompt"],
            "done_segments": doc["done_segments"],
            "total_segments": doc["total_segments"],
            "pending_segments": doc["pending_segments"],
            "batch_count": len(segments),
            "glossary": matched_glossary,
            "segments": segments,
        }

    def save_translations(
        self,
        doc_id: str,
        translations: dict[int | str, str],
        *,
        status: str = "done",
    ) -> dict[str, Any]:
        self.get_document_summary(doc_id)
        now = time.time()
        updated = 0
        with self._connect() as conn:
            for k, text in translations.items():
                try:
                    idx = int(k)
                except (TypeError, ValueError):
                    continue
                cur = conn.execute(
                    """
                    UPDATE segments
                    SET translated_text = ?, status = ?, updated_at = ?
                    WHERE doc_id = ? AND seg_index = ?
                    """,
                    (str(text), status, now, doc_id, idx),
                )
                updated += cur.rowcount
            conn.execute(
                "UPDATE documents SET updated_at = ? WHERE doc_id = ?", (now, doc_id)
            )
        summary = self.get_document_summary(doc_id)
        summary["saved_count"] = updated
        return summary

    def reset_segment(self, doc_id: str, seg_index: int) -> dict[str, Any]:
        self.get_document_summary(doc_id)
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE segments
                SET translated_text = '', status = 'pending', updated_at = ?
                WHERE doc_id = ? AND seg_index = ?
                """,
                (now, doc_id, int(seg_index)),
            )
            conn.execute(
                "UPDATE documents SET updated_at = ? WHERE doc_id = ?", (now, doc_id)
            )
        return self.get_document_summary(doc_id)

    def get_segments_page(
        self,
        doc_id: str,
        *,
        filter_status: str = "all",
        page: int = 1,
        page_size: int = 40,
        search: str = "",
    ) -> dict[str, Any]:
        page = max(1, page)
        page_size = max(1, min(page_size, 200))
        where_clauses = ["doc_id = ?"]
        params: list[Any] = [doc_id]

        if filter_status in {"pending", "done", "edited"}:
            where_clauses.append("status = ?")
            params.append(filter_status)
        if search.strip():
            like = f"%{search.strip()}%"
            where_clauses.append("(source_text LIKE ? OR translated_text LIKE ?)")
            params.extend([like, like])

        where_sql = " AND ".join(where_clauses)
        offset = (page - 1) * page_size

        with self._connect() as conn:
            total_filtered = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM segments WHERE {where_sql}", params
                ).fetchone()[0]
            )
            rows = conn.execute(
                f"""
                SELECT seg_index, source_text, translated_text, status, context_key
                FROM segments
                WHERE {where_sql}
                ORDER BY seg_index ASC
                LIMIT ? OFFSET ?
                """,
                [*params, page_size, offset],
            ).fetchall()

        return {
            "page": page,
            "page_size": page_size,
            "total_filtered": total_filtered,
            "total_pages": max(1, (total_filtered + page_size - 1) // page_size),
            "items": [
                {
                    "seg_index": int(r["seg_index"]),
                    "source_text": r["source_text"],
                    "translated_text": r["translated_text"],
                    "status": r["status"],
                    "context_key": r["context_key"],
                }
                for r in rows
            ],
        }

    def get_all_segments(self, doc_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT seg_index, source_text, translated_text, status, context_key
                FROM segments
                WHERE doc_id = ?
                ORDER BY seg_index ASC
                """,
                (doc_id,),
            ).fetchall()
        return [
            {
                "seg_index": int(r["seg_index"]),
                "source_text": r["source_text"],
                "translated_text": r["translated_text"],
                "status": r["status"],
                "context_key": r["context_key"],
            }
            for r in rows
        ]

    def get_glossary(self, doc_id: str) -> list[dict[str, str]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT src, dst, note FROM glossary WHERE doc_id = ? ORDER BY src ASC",
                (doc_id,),
            ).fetchall()
        return [{"src": r["src"], "dst": r["dst"], "note": r["note"]} for r in rows]

    def upsert_glossary(
        self, doc_id: str, entries: dict[str, str], note: str = ""
    ) -> list[dict[str, str]]:
        self.get_document_summary(doc_id)
        with self._connect() as conn:
            for src, dst in entries.items():
                src_s = str(src).strip()
                dst_s = str(dst).strip()
                if not src_s:
                    continue
                conn.execute(
                    """
                    INSERT INTO glossary (doc_id, src, dst, note)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(doc_id, src) DO UPDATE SET dst = excluded.dst, note = excluded.note
                    """,
                    (doc_id, src_s, dst_s, note),
                )
        return self.get_glossary(doc_id)

    def delete_glossary_term(self, doc_id: str, src: str) -> list[dict[str, str]]:
        self.get_document_summary(doc_id)
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM glossary WHERE doc_id = ? AND src = ?", (doc_id, src)
            )
        return self.get_glossary(doc_id)

    def delete_document(self, doc_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT stored_source_path FROM documents WHERE doc_id = ?", (doc_id,)
            ).fetchone()
            if not row:
                return False
            stored_path = row["stored_source_path"]
            conn.execute("DELETE FROM documents WHERE doc_id = ?", (doc_id,))
        if stored_path and os.path.exists(stored_path):
            try:
                os.remove(stored_path)
            except OSError:
                pass
        return True
