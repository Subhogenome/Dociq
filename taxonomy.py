"""
core/qa.py
----------
Answer natural-language questions against the document library.

Two modes:
  - answer_from_library(question)       → searches the full taxonomy
  - answer_from_content(question, text) → answers from a single in-memory text
                                          (used by Quick Chat — no taxonomy involved)
"""

import os
import logging

from config    import CACHE_DIR, TAXONOMY_FILE
from utils.io  import load_json
from utils.llm import chat, chat_json

log = logging.getLogger(__name__)

_ANSWER_SYSTEM = (
    "You are a precise document analyst. "
    "Answer ONLY from the provided documents. "
    "Never hallucinate. If the answer is not in the documents, say so explicitly. "
    "Cite the source file name. For audio transcripts, cite [HH:MM:SS] markers."
)


def answer_from_library(question: str) -> str:
    """
    Find the most relevant documents in the taxonomy, load their cached text,
    and answer the question.
    """
    data = load_json(TAXONOMY_FILE, {})
    records: list = data.get("global_records", [])

    if not records:
        return "The document library is empty. Please upload and ingest some files first."

    safe_records = [
        " | ".join(str(x) for x in r) if isinstance(r, list) else str(r)
        for r in records
    ]

    # Ask LLM which files are most relevant
    selection = chat_json(
        f"Query: {question}\n\n"
        f"Library records:\n" + "\n".join(safe_records) + "\n\n"
        f"Which files are most relevant to the query? "
        f"Return JSON: {{\"best_files\": [\"filename1\", \"filename2\"]}} (max 10 files)",
    )

    best_files: list[str] = (
        selection.get("best_files", []) if isinstance(selection, dict) else []
    )

    # Fallback: use first 10 records
    if not best_files:
        best_files = [
            str(r).split("|")[0].replace("FILE:", "").strip()
            for r in safe_records[:10]
        ]

    # Load cached content for each selected file
    context: dict[str, str] = {}
    for fname in best_files:
        fname = str(fname).strip()
        cache = os.path.join(CACHE_DIR, fname + ".txt")
        if os.path.exists(cache):
            with open(cache, "r", encoding="utf-8", errors="ignore") as f:
                context[fname] = f.read()[:10_000]

    if not context:
        return "Could not load content for the relevant files. Try re-ingesting them."

    import json
    return chat(
        f"Question: {question}\n\n"
        f"Source documents:\n{json.dumps(context, ensure_ascii=False)}\n\n"
        f"Answer the question using only the source documents above.",
        system=_ANSWER_SYSTEM,
        max_tokens=2048,
    )


def answer_from_content(question: str, content: str) -> str:
    """
    Answer a question using only the provided in-memory content.
    Used by Quick Chat — no taxonomy or disk access.
    """
    return chat(
        f"Question: {question}\n\n"
        f"Document content:\n{content[:15_000]}\n\n"
        f"Answer the question using only the document content above. "
        f"If the answer is not in the document, say: "
        f"'I cannot find that in this document.'",
        system=_ANSWER_SYSTEM,
        max_tokens=2048,
    )
