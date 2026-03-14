"""
utils/chunker.py
----------------
Sliding-window text chunker used before sending long documents to the LLM.
"""

from config import CHUNK_SIZE, CHUNK_OVERLAP


def chunk_text(text: str) -> list[str]:
    """
    Split text into overlapping chunks of CHUNK_SIZE characters,
    stepping forward by (CHUNK_SIZE - CHUNK_OVERLAP) each time.

    Returns a list with at least one element even for empty input.
    """
    if not text:
        return [""]

    chunks = []
    start  = 0
    while start < len(text):
        chunks.append(text[start : start + CHUNK_SIZE])
        start += CHUNK_SIZE - CHUNK_OVERLAP

    return chunks
