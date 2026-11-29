"""Verified selection and bounded, deduplicated verb-form diagnostics."""

import hashlib
import json
import logging
import sqlite3
from datetime import UTC, datetime

from backend.settings import diki_cache_directory, logs_directory
from external_apis.diki_api import DikiApi, resolve_lookup
from external_apis.diki_resources import file_lock
from external_apis.diki_verb_forms import VERSION, select_forms

MODEL = "Basic [reverse+audio+verb_forms]"
DECK = "English::9#-verb-forms"
MAPPING = {
    "englishField": "en_word",
    "translationField": "pl_translation",
    "audioField": "audio_en",
    "imageField": "image",
}


def record_issues(resources, query, content, issues, meanings=()):
    if not issues:
        return
    directory = (
        logs_directory() if resources.root == diki_cache_directory() else resources.root / "logs"
    )
    details = {
        "event": "diki_verb_form_edge_case",
        "query": query,
        "htmlDigest": hashlib.sha256(content).hexdigest(),
        "issues": sorted(set(issues)),
        "meaningIds": sorted({m["source"]["id"] for m in meanings if m.get("source")}),
    }
    key = hashlib.sha256(json.dumps(details, sort_keys=True).encode()).hexdigest()
    try:
        with file_lock(resources.root / "cache.lock"), resources.db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS verb_form_diagnostics (id TEXT PRIMARY KEY)")
            if db.execute("SELECT 1 FROM verb_form_diagnostics WHERE id=?", (key,)).fetchone():
                return
            directory.mkdir(parents=True, exist_ok=True)
            with (directory / "diki-verb-forms.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(
                    json.dumps(
                        {**details, "time": datetime.now(UTC).isoformat()}, ensure_ascii=False
                    )
                    + "\n"
                )
            db.execute("INSERT INTO verb_form_diagnostics VALUES (?)", (key,))
    except (OSError, sqlite3.Error):
        logging.getLogger(__name__).exception("Could not write verb-form diagnostic")


def selected_forms(diki, draft):
    if not isinstance(diki, DikiApi) or draft.get("verbFormsVersion") != VERSION:
        return [], []
    if not any(
        item.get("source")
        for group in draft.get("groups", [])
        if isinstance(group, list)
        for item in group
        if isinstance(item, dict)
    ):
        return [], []
    query = draft.get("lookupQuery") or draft.get("resolvedWord") or draft.get("word")
    if not isinstance(query, str):
        return [], ["selected_meaning_unresolved"]
    content = diki.resources._cached(query, "html")
    if not isinstance(content, bytes):
        return [], ["source_html_unavailable"]
    result = resolve_lookup(content.decode("utf-8"), draft.get("resolvedWord") or query)
    if not any(meaning.get("source") for meaning in result.meanings):
        return [], []
    forms, issues = select_forms(draft.get("groups", []), result.meanings)
    record_issues(diki.resources, query, content, issues, result.meanings)
    return forms, issues
