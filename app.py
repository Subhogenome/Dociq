"""
app.py
------
DocIQ — Document Intelligence Platform
Streamlit UI entry point. Contains ONLY UI code.
All document processing, taxonomy, and Q&A logic lives in core/ and utils/.

Modes:
  📚 Library  — ingest files permanently, chat across the full corpus
  ⚡ Quick Chat — upload one file, ask questions instantly, nothing persisted

Run:
    streamlit run app.py

Required env:
    GROQ_API_KEY

Optional env:
    GROQ_CHAT_MODEL       (default: llama-3.3-70b-versatile)
    GROQ_AUDIO_MODEL      (default: whisper-large-v3-turbo)
    AZURE_DI_ENDPOINT     (enables high-quality OCR for PDFs/images)
    AZURE_DI_KEY
"""

import os
import uuid

import streamlit as st

from core.extractor import extract_in_memory
from core.taxonomy  import list_ingested_files, get_cached_content
from core.qa        import answer_from_library, answer_from_content
from core.versions  import ingest_files, delete_file, restore_version, get_history
from utils.io       import load_json, atomic_write
from config         import CHAT_FILE

# ── Page config ───────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="DocIQ · Document Intelligence",
    page_icon="📚",
    layout="wide",
    initial_sidebar_state="expanded",
)


# ── Session state initialisation ──────────────────────────────────────────────
def _init_state() -> None:
    if "sessions" not in st.session_state:
        saved = load_json(CHAT_FILE, {})
        if saved:
            st.session_state.sessions = saved
        else:
            sid = str(uuid.uuid4())
            st.session_state.sessions = {sid: {"title": "New Chat", "messages": []}}
        st.session_state.current_sid = list(st.session_state.sessions.keys())[-1]

    defaults = {
        "app_mode":    "library",
        "qc_content":  None,
        "qc_filename": None,
        "qc_messages": [],
    }
    for key, val in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = val


def _save_sessions() -> None:
    atomic_write(st.session_state.sessions, CHAT_FILE)


def _new_chat() -> None:
    sid = str(uuid.uuid4())
    st.session_state.sessions[sid] = {"title": "New Chat", "messages": []}
    st.session_state.current_sid   = sid
    _save_sessions()


def _delete_chat(sid: str) -> None:
    st.session_state.sessions.pop(sid, None)
    if not st.session_state.sessions:
        _new_chat()
    else:
        st.session_state.current_sid = list(st.session_state.sessions.keys())[-1]
    _save_sessions()


_init_state()

# ── Sidebar ───────────────────────────────────────────────────────────────────
with st.sidebar:
    st.title("📚 DocIQ")
    st.caption("Document Intelligence Platform")
    st.divider()

    mode_choice = st.radio(
        "Mode",
        ["📚 Library", "⚡ Quick Chat"],
        horizontal=True,
        index=0 if st.session_state.app_mode == "library" else 1,
    )
    st.session_state.app_mode = "library" if "Library" in mode_choice else "quickchat"
    st.divider()

    # ── Library sidebar: chat history ────────────────────────────────────────
    if st.session_state.app_mode == "library":
        st.button("➕ New Chat", on_click=_new_chat,
                  use_container_width=True, type="primary")

        for sid in reversed(list(st.session_state.sessions.keys())):
            is_curr = sid == st.session_state.current_sid
            cols    = st.columns([5, 1])
            cols[0].button(
                st.session_state.sessions[sid]["title"],
                key=f"sel_{sid}",
                type="primary" if is_curr else "secondary",
                use_container_width=True,
                on_click=lambda s=sid: setattr(st.session_state, "current_sid", s),
            )
            if cols[1].button("✕", key=f"del_{sid}", help="Delete this chat"):
                _delete_chat(sid)
                st.rerun()

        st.divider()
        if st.button("🗑️ Clear all chats", use_container_width=True):
            if os.path.exists(CHAT_FILE):
                os.remove(CHAT_FILE)
            _new_chat()
            st.rerun()

    # ── Quick Chat sidebar ────────────────────────────────────────────────────
    else:
        if st.session_state.qc_filename:
            st.success(f"📄 {st.session_state.qc_filename}")
            st.caption(f"{len(st.session_state.qc_content or ''):,} chars extracted")
            if st.button("✕ Clear file", use_container_width=True):
                st.session_state.qc_content  = None
                st.session_state.qc_filename = None
                st.session_state.qc_messages = []
                st.rerun()
        else:
            st.info("Upload a file on the right to begin.")


# ── Main header ───────────────────────────────────────────────────────────────
st.title("📚 DocIQ — Document Intelligence")

# ═════════════════════════════════════════════════════════════════════════════
# QUICK CHAT MODE
# ═════════════════════════════════════════════════════════════════════════════
if st.session_state.app_mode == "quickchat":
    st.caption(
        "⚡ **Quick Chat** — upload one file and ask questions instantly. "
        "Nothing is saved to the library."
    )

    if st.session_state.qc_content is None:
        up = st.file_uploader(
            "Upload a file to chat with",
            type=["pdf", "docx", "txt", "md", "csv", "xlsx",
                  "mp3", "wav", "m4a", "mp4"],
        )
        if up:
            with st.spinner(f"Extracting **{up.name}**…"):
                text = extract_in_memory(up)

            if not text or len(text.strip()) < 10:
                st.error("Could not extract any content from this file.")
            else:
                st.session_state.qc_content  = text
                st.session_state.qc_filename = up.name
                st.session_state.qc_messages = []
                st.rerun()

    else:
        st.info(
            f"📄 **{st.session_state.qc_filename}** — "
            f"{len(st.session_state.qc_content):,} chars"
        )
        st.divider()

        for msg in st.session_state.qc_messages:
            with st.chat_message(msg["role"]):
                st.write(msg["content"])

        if prompt := st.chat_input("Ask anything about this file…"):
            with st.chat_message("user"):
                st.write(prompt)
            st.session_state.qc_messages.append({"role": "user", "content": prompt})

            with st.spinner("Thinking…"):
                answer = answer_from_content(prompt, st.session_state.qc_content)

            with st.chat_message("assistant"):
                st.write(answer)
            st.session_state.qc_messages.append({"role": "assistant", "content": answer})
            st.rerun()


# ═════════════════════════════════════════════════════════════════════════════
# LIBRARY MODE
# ═════════════════════════════════════════════════════════════════════════════
else:
    # ── Document Manager ─────────────────────────────────────────────────────
    with st.expander("📂 Document Manager", expanded=False):
        tab_upload, tab_manage = st.tabs(["📥 Upload & Ingest", "🔄 Manage & Versions"])

        # ── Upload ────────────────────────────────────────────────────────────
        with tab_upload:
            new_files = st.file_uploader(
                "Upload files to add to the library",
                type=["pdf", "docx", "txt", "md", "csv", "xlsx",
                      "mp3", "wav", "m4a", "mp4"],
                accept_multiple_files=True,
                key="lib_upload",
            )
            if st.button(
                "📥 Ingest to Library",
                type="primary",
                use_container_width=True,
                disabled=not new_files,
            ):
                with st.spinner("Ingesting and analyzing…"):
                    names = ingest_files(new_files)
                st.success(f"✅ Ingested {len(names)} file(s): {', '.join(names)}")
                st.rerun()

        # ── Manage / Versions ─────────────────────────────────────────────────
        with tab_manage:
            ingested = list_ingested_files()
            if not ingested:
                st.info("Library is empty — upload files above.")
            else:
                selected = st.selectbox("Select a file", ingested)

                col_del, col_up = st.columns(2)

                # Delete
                if col_del.button("🗑️ Delete", use_container_width=True, type="primary"):
                    delete_file(selected)
                    st.success(f"Deleted `{selected}`")
                    st.rerun()

                # Version update
                replacement = col_up.file_uploader(
                    f"Replace `{selected}`", key="replace_upload"
                )
                if col_up.button(
                    "⬆️ Update Version",
                    use_container_width=True,
                    disabled=not replacement,
                ):
                    with st.spinner("Updating…"):
                        ingest_files([replacement], update_target=selected)
                    st.success(f"Updated `{selected}`")
                    st.rerun()

                # Version history
                history = get_history(selected)
                if history:
                    st.divider()
                    st.caption(f"📜 {len(history)} prior version(s) for `{selected}`")
                    for entry in history[:5]:
                        c1, c2 = st.columns([5, 1])
                        c1.text(f"{entry['timestamp']} — {entry.get('note','')}")
                        if c2.button("↩ Restore", key=f"restore_{entry['archived_name']}"):
                            with st.spinner("Restoring…"):
                                restore_version(selected, entry["archived_name"])
                            st.success("Version restored!")
                            st.rerun()

    st.divider()

    # ── Ensure current session is valid ───────────────────────────────────────
    if st.session_state.current_sid not in st.session_state.sessions:
        _new_chat()

    curr = st.session_state.sessions[st.session_state.current_sid]

    # ── Chat history display ──────────────────────────────────────────────────
    for msg in curr["messages"]:
        with st.chat_message(msg["role"]):
            st.write(msg["content"])

    # ── Chat input ────────────────────────────────────────────────────────────
    if not list_ingested_files():
        st.info(
            "📂 Your library is empty. Open **Document Manager** above to upload files, "
            "then come back here to ask questions."
        )

    if prompt := st.chat_input("Ask a question about your document library…"):
        with st.chat_message("user"):
            st.write(prompt)
        curr["messages"].append({"role": "user", "content": prompt})

        with st.spinner("Searching library…"):
            answer = answer_from_library(prompt)

        with st.chat_message("assistant"):
            st.write(answer)
        curr["messages"].append({"role": "assistant", "content": answer})

        # Auto-title the chat after first question
        if curr["title"] == "New Chat" and len(curr["messages"]) == 2:
            from utils.llm import chat as llm_chat
            curr["title"] = " ".join(
                llm_chat(
                    f"Give a 1–4 word title for this question: '{prompt}'",
                    max_tokens=20,
                ).split()[:4]
            )

        _save_sessions()
        st.rerun()
