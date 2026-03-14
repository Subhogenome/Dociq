"""
config.py
---------
Single source of truth for all environment variables and constants.
Every other module imports from here — no bare os.environ calls elsewhere.
"""

import os
from dotenv import load_dotenv

load_dotenv()

# ── Groq ──────────────────────────────────────────────────────────────────────
GROQ_API_KEY     = os.environ.get("GROQ_API_KEY", "")
GROQ_CHAT_MODEL  = os.environ.get("GROQ_CHAT_MODEL",  "llama-3.3-70b-versatile")
GROQ_AUDIO_MODEL = os.environ.get("GROQ_AUDIO_MODEL", "whisper-large-v3-turbo")

# ── Azure Document Intelligence (optional — better OCR for PDFs/images) ───────
AZURE_DI_ENDPOINT = os.environ.get("AZURE_DI_ENDPOINT", "")
AZURE_DI_KEY      = os.environ.get("AZURE_DI_KEY", "")

# ── Storage paths ─────────────────────────────────────────────────────────────
SANDBOX_DIR    = os.path.abspath("documents")    # uploaded files live here
CACHE_DIR      = os.path.abspath("text_cache")  # extracted text cached here

TAXONOMY_FILE  = "taxonomy.json"
CHAT_FILE      = "chat_history.json"
VERSIONS_FILE  = "version_history.json"
REVIEW_FILE    = "review_queue.json"
PROCESSED_FILE = "processed.json"

# ── LLM / pipeline ────────────────────────────────────────────────────────────
CHUNK_SIZE     = 8_000   # characters per chunk sent to LLM
CHUNK_OVERLAP  = 500     # overlap between chunks
CONFIDENCE_MIN = 60      # below this → send to review queue instead of taxonomy
LLM_RETRIES    = 4
AUDIO_EXTS     = {"mp3", "wav", "m4a", "mp4", "ogg", "flac"}

# Ensure directories exist at import time
os.makedirs(SANDBOX_DIR, exist_ok=True)
os.makedirs(CACHE_DIR,   exist_ok=True)
