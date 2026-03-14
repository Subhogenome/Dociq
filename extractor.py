"""
core/taxonomy.py
----------------
Analyze, classify, and store documents in a persistent theme taxonomy.

Every ingested file is:
  1. Extracted to plain text (via core.extractor, with caching)
  2. Analyzed by the LLM into a structured summary
  3. Assigned a theme and subtheme
  4. Stored in taxonomy.json and a flat global_records list for fast retrieval

Public API:
    process_file(filename)          — full ingest pipeline (idempotent)
    remove_file(filename)           — purge all references
    get_cached_content(filename)    — return cached text
    list_ingested_files()           — list all indexed filenames
    load_taxonomy() / save_taxonomy()
"""

import os
import logging

import filelock

from config           import (SANDBOX_DIR, CACHE_DIR, TAXONOMY_FILE,
                               REVIEW_FILE, PROCESSED_FILE, CONFIDENCE_MIN)
from core.extractor   import extract
from utils.io         import load_json, atomic_write
from utils.chunker    import chunk_text
from utils.llm        import chat_json

log = logging.getLogger(__name__)

# ── Analysis schema sent to the LLM ──────────────────────────────────────────
_ANALYSIS_SCHEMA = {
    "purpose":               "one sentence",
    "category":              "string",
    "key_entities":          ["entity1", "entity2"],
    "domain":                "string",
    "core_summary":          "2–3 sentence summary",
    "document_type":         "contract|report|invoice|policy|memo|dataset|other",
    "time_sensitivity":      "archival|current|time-bound",
    "named_dates":           ["YYYY-MM-DD"],
    "action_required":       "true|false",
    "sentiment":             "neutral|positive|negative|urgent",
    "language":              "en",
    "confidence_of_analysis": 90,
}


# ── Taxonomy persistence ──────────────────────────────────────────────────────

def load_taxonomy() -> tuple[dict, list]:
    """Return (themes_dict, global_records_list)."""
    data = load_json(TAXONOMY_FILE, {})
    return data.get("themes", {}), data.get("global_records", [])


def save_taxonomy(themes: dict, records: list) -> None:
    atomic_write({"themes": themes, "global_records": records}, TAXONOMY_FILE)


# ── Document analysis ─────────────────────────────────────────────────────────

def _analyze_chunk(chunk: str, filename: str) -> dict:
    result = chat_json(
        f"Analyze this document excerpt. Return STRICT JSON matching this schema:\n"
        f"{_ANALYSIS_SCHEMA}\n\nDocument ({filename}):\n{chunk}",
        max_tokens=1024,
    )
    return result if isinstance(result, dict) else {}


def _analyze_document(content: str, filename: str) -> dict:
    """
    Analyze a full document, chunking if needed.
    For multi-chunk docs the LLM merges partial summaries into one final dict.
    """
    chunks = chunk_text(content)

    if len(chunks) == 1:
        return _analyze_chunk(chunks[0], filename)

    # Analyze each chunk, collect summaries, then merge
    summaries = [
        _analyze_chunk(c, filename).get("core_summary", "")
        for c in chunks
    ]
    summaries = [s for s in summaries if s]
    if not summaries:
        return {}

    merged = chat_json(
        f"Merge these partial document summaries into one STRICT JSON matching schema:\n"
        f"{_ANALYSIS_SCHEMA}\n\nPartial summaries:\n{summaries}",
        max_tokens=1024,
    )
    return merged if isinstance(merged, dict) else {}


# ── Content cache ─────────────────────────────────────────────────────────────

def get_cached_content(filename: str) -> str:
    """Return cached content or extract and cache it now."""
    cache_path = os.path.join(CACHE_DIR, filename + ".txt")

    if os.path.exists(cache_path):
        with open(cache_path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()

    content = extract(os.path.join(SANDBOX_DIR, filename), filename)
    if not content or not content.strip():
        content = f"No content could be extracted from {filename}"

    with open(cache_path, "w", encoding="utf-8") as f:
        f.write(content)

    return content


# ── File management ───────────────────────────────────────────────────────────

def remove_file(filename: str) -> None:
    """Purge all taxonomy references and processed-log entry for a file."""
    themes, records = load_taxonomy()

    records = [r for r in records if not str(r).startswith(f"FILE: {filename} |")]

    for theme in list(themes.keys()):
        for sub in list(themes[theme].keys()):
            themes[theme][sub] = [e for e in themes[theme][sub] if e[0] != filename]

    save_taxonomy(themes, records)

    processed = set(load_json(PROCESSED_FILE, []))
    processed.discard(filename)
    atomic_write(list(processed), PROCESSED_FILE)


def list_ingested_files() -> list[str]:
    """Return sorted list of all filenames that have been indexed."""
    _, records = load_taxonomy()
    return sorted(
        set(str(r).split("|")[0].replace("FILE:", "").strip() for r in records)
    )


# ── Main ingest pipeline ──────────────────────────────────────────────────────

def process_file(filename: str) -> None:
    """
    Full ingest pipeline for one file. Idempotent — skips already-processed files.

    Steps:
        1. Acquire per-file lock (safe for concurrent ingestion)
        2. Extract + cache content
        3. Analyze with LLM
        4. Assign theme (with confidence gating → review queue if low)
        5. Assign subtheme
        6. Write to taxonomy + global_records
    """
    lock_path = os.path.join(CACHE_DIR, filename + ".lock")

    with filelock.FileLock(lock_path):
        processed = set(load_json(PROCESSED_FILE, []))
        if filename in processed:
            log.debug("[%s] Already processed — skipping.", filename)
            return

        # ── Extract ───────────────────────────────────────────────────────────
        content = get_cached_content(filename)
        if not content or len(content.strip()) < 10:
            log.warning("[%s] No extractable content — skipping.", filename)
            return

        # ── Analyze ───────────────────────────────────────────────────────────
        summary = _analyze_document(content, filename)
        if not summary:
            log.warning("[%s] Analysis returned empty — skipping.", filename)
            return

        themes, records = load_taxonomy()

        # ── Theme assignment ──────────────────────────────────────────────────
        theme_res = chat_json(
            f"Existing themes: {list(themes.keys())}\n"
            f"Document summary: {summary}\n\n"
            f"Select the best existing theme or propose a short new one.\n"
            f"Return JSON: {{\"theme\": \"...\", \"confidence\": 85}}",
        )
        theme = theme_res.get("theme", "General") if isinstance(theme_res, dict) else "General"
        conf  = theme_res.get("confidence", 100)  if isinstance(theme_res, dict) else 100

        # Low-confidence → send to review queue, do not index yet
        if conf < CONFIDENCE_MIN:
            review = load_json(REVIEW_FILE, [])
            review.append({
                "file":             filename,
                "suggested_theme":  theme,
                "summary":          summary,
            })
            atomic_write(review, REVIEW_FILE)
            processed.add(filename)
            atomic_write(list(processed), PROCESSED_FILE)
            log.info("[%s] Low confidence (%d) → review queue.", filename, conf)
            return

        # ── Subtheme assignment ───────────────────────────────────────────────
        sub_res  = chat_json(
            f"Theme: {theme}\n"
            f"Existing subthemes: {list(themes.get(theme, {}).keys())}\n"
            f"Document summary: {summary}\n\n"
            f"Select or propose a subtheme. Return JSON: {{\"subtheme\": \"...\"}}",
        )
        subtheme = sub_res.get("subtheme", "General") if isinstance(sub_res, dict) else "General"

        # ── Store ─────────────────────────────────────────────────────────────
        themes.setdefault(theme, {}).setdefault(subtheme, [])
        themes[theme][subtheme].append([
            filename,
            summary.get("core_summary", ""),
            {
                "document_type": summary.get("document_type", ""),
                "sentiment":     summary.get("sentiment", "neutral"),
            },
        ])

        flat = (
            f"FILE: {filename} | "
            f"TOPIC: {subtheme} | "
            f"SUMMARY: {summary.get('core_summary', '')} | "
            f"KEYWORDS: {summary.get('key_entities', [])}"
        )
        records = [r for r in records if not str(r).startswith(f"FILE: {filename} |")]
        records.append(flat)
        save_taxonomy(themes, records)

        processed.add(filename)
        atomic_write(list(processed), PROCESSED_FILE)
        log.info("[%s] Indexed → %s → %s", filename, theme, subtheme)
