"""
core/extractor.py
-----------------
Extract plain text from any supported file type.

Priority:
  1. Azure Document Intelligence  (optional, high-quality OCR)
  2. Local library fallback       (pdfplumber, python-docx, pandas, plain text)
  3. Audio                        → chunked Groq Whisper transcription

Public API:
    extract(file_path, filename) -> str
    extract_in_memory(uploaded_file) -> str   (no disk write, for Quick Chat)
"""

import io
import os
import shutil
import subprocess
import tempfile
import time
import logging

import pdfplumber
import requests

from config    import AZURE_DI_ENDPOINT, AZURE_DI_KEY, AUDIO_EXTS
from utils.llm import transcribe

log = logging.getLogger(__name__)


# ── Azure Document Intelligence ───────────────────────────────────────────────

def _azure_di(path: str) -> str:
    """Send a file to Azure DI and return the markdown-formatted content."""
    url = (
        f"{AZURE_DI_ENDPOINT}/documentintelligence/documentModels/"
        f"prebuilt-layout:analyze"
        f"?api-version=2024-02-29-preview&outputContentFormat=markdown"
    )
    with open(path, "rb") as f:
        r = requests.post(
            url,
            headers={
                "Ocp-Apim-Subscription-Key": AZURE_DI_KEY,
                "Content-Type": "application/octet-stream",
            },
            data=f.read(),
            timeout=60,
        )
    r.raise_for_status()

    op_url = r.headers.get("Operation-Location") or r.headers.get("operation-location")
    if not op_url:
        raise RuntimeError("No Operation-Location header returned by Azure DI")

    for _ in range(60):
        time.sleep(1)
        poll = requests.get(
            op_url,
            headers={"Ocp-Apim-Subscription-Key": AZURE_DI_KEY},
            timeout=30,
        )
        data   = poll.json()
        status = data.get("status", "")
        if status == "succeeded":
            return data["analyzeResult"]["content"]
        if status == "failed":
            raise RuntimeError(f"Azure DI analysis failed: {data}")

    raise RuntimeError("Azure DI timed out after 60 s")


# ── Local fallback extraction ─────────────────────────────────────────────────

def _local(path: str, ext: str) -> str:
    """Extract text locally using open-source libraries."""

    if ext == "pdf":
        try:
            with pdfplumber.open(path) as pdf:
                return "\n\n".join(p.extract_text() or "" for p in pdf.pages)
        except Exception as exc:
            return f"PDF extraction failed: {exc}"

    if ext == "docx":
        try:
            import docx as _docx
            doc = _docx.Document(path)
            return "\n".join(p.text for p in doc.paragraphs)
        except Exception as exc:
            return f"DOCX extraction failed: {exc}"

    if ext in ("xlsx", "xls"):
        try:
            import pandas as pd
            return pd.read_excel(path).to_string(index=False)
        except Exception as exc:
            return f"XLSX extraction failed: {exc}"

    if ext == "csv":
        try:
            import pandas as pd
            return pd.read_csv(path).to_string(index=False)
        except Exception as exc:
            return f"CSV extraction failed: {exc}"

    # Plain text fallback
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    except Exception as exc:
        return f"Text read failed: {exc}"


# ── Audio: chunked transcription for large files ──────────────────────────────

def _transcribe_chunked(path: str, filename: str) -> str:
    """
    Transcribe audio using Groq Whisper.
    Files > 24 MB are split into 10-minute chunks via ffmpeg before sending.
    Each chunk is prefixed with an [HH:MM:SS] timestamp.
    """
    size_mb = os.path.getsize(path) / 1_048_576

    # Small files — send directly
    if size_mb <= 24:
        try:
            return transcribe(path)
        except Exception as exc:
            return f"Transcription failed: {exc}"

    # Large files — chunk with ffmpeg
    chunk_dir = tempfile.mkdtemp(prefix="dociq_chunks_")
    pattern   = os.path.join(chunk_dir, "chunk_%04d.mp3")
    log.info("[%s] %.1f MB — splitting into 10-min chunks…", filename, size_mb)

    subprocess.run(
        [
            "ffmpeg", "-y", "-i", path,
            "-vn", "-ac", "1", "-ar", "16000",
            "-b:a", "32k",
            "-f", "segment", "-segment_time", "600",
            pattern,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    chunks = sorted(f for f in os.listdir(chunk_dir) if f.endswith(".mp3"))
    parts  = []

    for i, chunk_name in enumerate(chunks):
        start = i * 600
        h, m, s = start // 3600, (start % 3600) // 60, start % 60
        ts    = f"[{h:02d}:{m:02d}:{s:02d}]"
        try:
            text = transcribe(os.path.join(chunk_dir, chunk_name))
            parts.append(f"{ts} {text}")
        except Exception:
            parts.append(f"{ts} [segment transcription failed]")

    shutil.rmtree(chunk_dir, ignore_errors=True)
    return "\n".join(parts) if parts else f"Transcription produced no output for {filename}."


# ── Public API ────────────────────────────────────────────────────────────────

def extract(file_path: str, filename: str) -> str:
    """
    Extract text from a file on disk.
    Tries Azure DI first (if configured), then falls back to local extraction.
    Audio files always go through Groq Whisper.
    """
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""

    # Audio
    if ext in AUDIO_EXTS:
        return f"TRANSCRIPT: {filename}\n" + _transcribe_chunked(file_path, filename)

    # Azure DI (optional, high-quality OCR)
    if AZURE_DI_ENDPOINT and AZURE_DI_KEY:
        try:
            content = _azure_di(file_path)
            log.info("[%s] Azure DI extraction succeeded (%d chars)", filename, len(content))
            return content
        except Exception as exc:
            log.warning("[%s] Azure DI failed (%s) — using local fallback", filename, exc)

    # Local fallback
    return _local(file_path, ext)


def extract_in_memory(uploaded_file) -> str:
    """
    Extract text from a Streamlit UploadedFile without writing to SANDBOX_DIR.
    Used by Quick Chat mode so files are never persisted to disk.
    """
    fname = uploaded_file.name
    ext   = fname.lower().rsplit(".", 1)[-1] if "." in fname else ""
    raw   = uploaded_file.getvalue()

    # Audio — must write to temp file for Groq / ffmpeg
    if ext in AUDIO_EXTS:
        with tempfile.NamedTemporaryFile(suffix=f".{ext}", delete=False) as tmp:
            tmp.write(raw)
            tmp_path = tmp.name
        try:
            return _transcribe_chunked(tmp_path, fname)
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    # PDF
    if ext == "pdf":
        try:
            with pdfplumber.open(io.BytesIO(raw)) as pdf:
                return "\n\n".join(p.extract_text() or "" for p in pdf.pages)
        except Exception as exc:
            return f"PDF error: {exc}"

    # DOCX
    if ext == "docx":
        try:
            import docx as _docx
            doc = _docx.Document(io.BytesIO(raw))
            return "\n".join(p.text for p in doc.paragraphs)
        except Exception as exc:
            return f"DOCX error: {exc}"

    # XLSX / CSV
    if ext in ("xlsx", "xls"):
        try:
            import pandas as pd
            return pd.read_excel(io.BytesIO(raw)).to_string(index=False)
        except Exception as exc:
            return f"XLSX error: {exc}"

    if ext == "csv":
        try:
            import pandas as pd
            return pd.read_csv(io.BytesIO(raw)).to_string(index=False)
        except Exception as exc:
            return f"CSV error: {exc}"

    # Plain text fallback
    return raw.decode("utf-8", errors="ignore")
