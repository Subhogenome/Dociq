# DocIQ — Document Intelligence Platform

Ingest any document into a persistent, searchable library — then ask questions  
across the full corpus in a multi-session chat interface.

---

## What it does

| Mode | Description |
|---|---|
| **📚 Library** | Upload files → auto-classify into a theme taxonomy → chat across all documents |
| **⚡ Quick Chat** | Upload one file → instant Q&A in-memory → nothing persisted |

### Library pipeline (per file)
1. **Extract** — PDF / DOCX / XLSX / CSV / TXT / audio (Groq Whisper)
2. **Analyze** — LLM produces a structured summary with category, key entities, sentiment
3. **Classify** — LLM assigns a theme + subtheme (low-confidence → review queue)
4. **Index** — stored in `taxonomy.json` with a flat global record for fast retrieval
5. **Cache** — raw text cached to `text_cache/` so re-ingestion is instant

### Version control
Every file update or delete archives the old copy with a timestamp suffix.  
Previous versions can be restored in one click from the Document Manager.

---

## Project structure

```
dociq/
├── app.py                  ← Streamlit UI (entry point, UI only)
├── config.py               ← all env vars & constants
│
├── core/
│   ├── __init__.py
│   ├── extractor.py        ← file → plain text (Azure DI or local fallback)
│   ├── taxonomy.py         ← analyze + classify + persist documents
│   ├── qa.py               ← answer questions from library or in-memory content
│   └── versions.py         ← ingest / delete / restore with version history
│
└── utils/
    ├── __init__.py
    ├── llm.py              ← Groq client (chat, chat_json, transcribe)
    ├── io.py               ← atomic JSON read/write helpers
    └── chunker.py          ← sliding-window text chunker
```

**Dependency rule:** `app.py` → `core/` → `utils/`  
Nothing imports upward. `app.py` never touches `utils/` directly.

---

## Setup

```bash
# 1. Enter the folder
cd dociq

# 2. Create a virtual environment
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure environment
cp .env.example .env
# Edit .env and add your GROQ_API_KEY

# 5. Run
streamlit run app.py
```

---

## Environment variables

| Variable | Required | Default | Description |
|---|---|---|---|
| `GROQ_API_KEY` | ✅ | — | [console.groq.com](https://console.groq.com) |
| `GROQ_CHAT_MODEL` | ❌ | `llama-3.3-70b-versatile` | Groq chat model |
| `GROQ_AUDIO_MODEL` | ❌ | `whisper-large-v3-turbo` | Groq Whisper model |
| `AZURE_DI_ENDPOINT` | ❌ | — | Enables high-quality OCR. Falls back to pdfplumber without it. |
| `AZURE_DI_KEY` | ❌ | — | Azure Document Intelligence key |

---

## Supported formats

| Format | Extraction method |
|---|---|
| PDF | Azure DI (if configured) → pdfplumber |
| DOCX | python-docx |
| XLSX / XLS | pandas + openpyxl |
| CSV | pandas |
| TXT / MD | direct UTF-8 |
| MP3, WAV, M4A, MP4 | Groq Whisper (chunked for files > 24 MB via ffmpeg) |

---

## Data files (auto-created, never commit)

| File / Folder | Purpose |
|---|---|
| `documents/` | Uploaded files |
| `text_cache/` | Extracted text cache (one `.txt` per file) |
| `taxonomy.json` | Theme → subtheme → file index |
| `chat_history.json` | All chat sessions |
| `version_history.json` | Archived version log |
| `review_queue.json` | Low-confidence classifications awaiting review |
| `processed.json` | Set of filenames that have been indexed |
