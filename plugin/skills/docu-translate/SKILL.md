---
name: docu-translate
description: Translate local documents (.txt, .md, .srt, .ass, .json, .docx, .epub, .xlsx, .pptx) directly using Antigravity with SQLite WAL chunk-level resume and the DocuTranslate side-pane bilingual proofreader.
---

# DocuTranslate-AGY Workflow

Use this skill whenever the user asks to translate a local document with DocuTranslate-AGY, resume an interrupted translation, refine a translated segment, or export a translated document.

## Core Principles

1. **Zero external API keys**: Antigravity (you) performs the translation directly.
2. **SQLite WAL checkpointing**: Persist every completed batch immediately via `save_translations` so progress survives session restarts or interruptions.
3. **Side-pane visibility**: Call `open_studio(doc_id=...)` right after importing and after completing batches so the user can watch live progress and proofread in the right side pane.

## Standard Workflow

1. **Import & Open Side Pane**
   - Call `import_document(file_path, target_lang, style_prompt)`.
   - Call `open_studio(doc_id)` to open/refresh the bilingual side-pane studio.
2. **Optional Glossary Alignment (for novels / technical papers)**
   - Inspect the first batch via `get_pending_batch(doc_id, limit=25)`.
   - If key proper nouns or technical terms appear, call `upsert_glossary(doc_id, entries)` before translating the rest so terminology stays consistent.
3. **Batch Translation Loop**
   - Call `get_pending_batch(doc_id, limit=20)` (adjust `limit` between `10` and `30` depending on average paragraph length).
   - Translate every segment faithfully into `target_lang`, strictly obeying the returned `glossary` and `style_prompt`, preserving inline formatting/placeholders/timestamps.
   - Immediately call `save_translations(doc_id, translations)` where keys are stringified `seg_index` values (e.g. `{"0": "...", "1": "..."}`).
   - For very large documents (>100 segments), you may delegate independent batches in parallel using `self` subagents (`invoke_subagent` with `TypeName="self"`), each calling `get_pending_batch(doc_id, limit=..., offset=...)` and `save_translations(doc_id, ...)`.
   - When `pending_segments == 0`, call `open_studio(doc_id)` to refresh the side pane.
4. **Export**
   - Call `export_document(doc_id, mode="replace")` (or `mode="bilingual"` / `mode="bilingual_html"` as requested) and report the clickable `file://` output path to the user.
