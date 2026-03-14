"""
core/versions.py
----------------
Simple file version control for the document library.

Every time a file is updated or deleted, the old copy is archived
(renamed with a timestamp suffix) so it can be restored later.

Public API:
    ingest_files(uploaded_files, update_target)  — add / update files
    delete_file(filename)                        — archive + purge from taxonomy
    restore_version(filename, archived_name)     — revert to a prior version
    get_history(filename)                        — list archived versions
"""

import os
import logging
from datetime import datetime

from config        import SANDBOX_DIR, CACHE_DIR, VERSIONS_FILE
from core.taxonomy import process_file, remove_file
from utils.io      import load_json, atomic_write

log = logging.getLogger(__name__)


# ── Archive helper ────────────────────────────────────────────────────────────

def _archive(filename: str) -> str:
    """
    Rename the current file + its cache with a timestamp suffix.
    Returns the archive filename (e.g. 'report_v20240315_143022.pdf').
    """
    ts   = datetime.now().strftime("%Y%m%d_%H%M%S")
    name, ext = os.path.splitext(filename)
    arch = f"{name}_v{ts}{ext}"

    for src, dst in [
        (os.path.join(SANDBOX_DIR, filename),          os.path.join(SANDBOX_DIR, arch)),
        (os.path.join(CACHE_DIR,   filename + ".txt"), os.path.join(CACHE_DIR,   arch + ".txt")),
    ]:
        if os.path.exists(src):
            os.rename(src, dst)

    return arch


def _record_version(filename: str, arch: str, note: str) -> None:
    """Append an entry to the version history for `filename`."""
    history = load_json(VERSIONS_FILE, {})
    history.setdefault(filename, []).insert(0, {
        "timestamp":     datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "archived_name": arch,
        "note":          note,
    })
    atomic_write(history, VERSIONS_FILE)


# ── Public API ────────────────────────────────────────────────────────────────

def ingest_files(uploaded_files, update_target: str | None = None) -> list[str]:
    """
    Save uploaded files to SANDBOX_DIR and run the taxonomy pipeline.

    Args:
        uploaded_files: list of Streamlit UploadedFile objects
        update_target:  if set, archive the existing file of that name first
                        (version update flow)

    Returns:
        List of ingested filenames.
    """
    ingested = []

    for uf in uploaded_files:
        try:
            final_name = update_target or uf.name

            # Archive existing copy if this is a version update
            if update_target and os.path.exists(os.path.join(SANDBOX_DIR, update_target)):
                arch = _archive(update_target)
                _record_version(update_target, arch, "Version Update")
                remove_file(update_target)

            # Write new file
            dest = os.path.join(SANDBOX_DIR, final_name)
            with open(dest, "wb") as f:
                f.write(uf.getbuffer())

            # Clear stale cache
            cache = os.path.join(CACHE_DIR, final_name + ".txt")
            if os.path.exists(cache):
                os.remove(cache)

            process_file(final_name)
            ingested.append(final_name)
            log.info("Ingested: %s", final_name)

        except Exception as exc:
            log.error("Ingest failed for %s: %s", uf.name, exc)

    return ingested


def delete_file(filename: str) -> bool:
    """
    Archive the file (preserves it for potential restore),
    remove from taxonomy, and delete the sandbox + cache copies.
    """
    try:
        arch = _archive(filename)
        _record_version(filename, arch, "Deleted")
        remove_file(filename)

        for path in [
            os.path.join(SANDBOX_DIR, filename),
            os.path.join(CACHE_DIR,   filename + ".txt"),
        ]:
            if os.path.exists(path):
                os.remove(path)

        log.info("Deleted: %s (archived as %s)", filename, arch)
        return True

    except Exception as exc:
        log.error("delete_file(%s) failed: %s", filename, exc)
        return False


def restore_version(filename: str, archived_name: str) -> bool:
    """
    Swap the current file out (archive it) and restore `archived_name` as
    the active copy, then re-run the taxonomy pipeline on it.
    """
    try:
        # Archive whatever is currently active
        if os.path.exists(os.path.join(SANDBOX_DIR, filename)):
            arch = _archive(filename)
            _record_version(filename, arch, "Auto-archived before restore")

        remove_file(filename)

        # Move the archived version back into place
        for src, dst in [
            (os.path.join(SANDBOX_DIR, archived_name),          os.path.join(SANDBOX_DIR, filename)),
            (os.path.join(CACHE_DIR,   archived_name + ".txt"), os.path.join(CACHE_DIR,   filename + ".txt")),
        ]:
            if os.path.exists(src):
                os.rename(src, dst)

        process_file(filename)
        log.info("Restored %s from %s", filename, archived_name)
        return True

    except Exception as exc:
        log.error("restore_version(%s) failed: %s", filename, exc)
        return False


def get_history(filename: str) -> list[dict]:
    """Return the version history list for a given filename."""
    return load_json(VERSIONS_FILE, {}).get(filename, [])
