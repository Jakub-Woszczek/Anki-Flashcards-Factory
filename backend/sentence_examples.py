"""Resolve selected, meaning-linked Diki examples and record unusual cases."""

import hashlib
import json
import logging
import sqlite3
from datetime import UTC, datetime

from backend.settings import diki_cache_directory, logs_directory
from external_apis.diki_api import DikiApi, resolve_lookup
from external_apis.diki_resources import file_lock
from external_apis.diki_sentence_examples import render_candidate, unbolded_english_rows


def selected_sentence_field(diki, draft, word):
    """Return generated field HTML and issue codes without blocking note authoring."""
    if not isinstance(diki, DikiApi):
        return "", []
    query = draft.get("lookupQuery") or draft.get("resolvedWord") or word
    if not isinstance(query, str) or not query:
        return "", ["diki_query_missing"]
    content = diki.resources._cached(query, "html")
    if not isinstance(content, bytes):
        issues = ["source_html_unavailable"]
        record_issues(diki.resources, query, None, issues)
        return "", issues
    try:
        result = resolve_lookup(
            content.decode("utf-8", errors="replace"), draft.get("resolvedWord") or word
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        issues = ["diki_sentence_parse_failed"]
        record_issues(diki.resources, query, content, issues)
        return "", issues
    if result.word != word:
        issues = ["resolved_headword_changed"]
        record_issues(diki.resources, query, content, issues)
        return "", issues

    rows = []
    issues = []
    groups = draft.get("groups", [])
    for index, group in enumerate(groups if isinstance(groups, list) else []):
        if not isinstance(group, list):
            continue
        if index >= len(result.meanings):
            if any(isinstance(item, dict) and item.get("selected") for item in group):
                issues.append("selected_meaning_index_unavailable")
            continue
        meaning = result.meanings[index]
        selected = []
        for item in group:
            if not isinstance(item, dict) or not item.get("selected") or item.get("isBreak"):
                continue
            original = item.get("original", item.get("value"))
            value = item.get("value")
            if not isinstance(original, str) or original not in meaning["translations"]:
                issues.append("selected_translation_not_in_source_row")
                continue
            if value != original:
                issues.append("edited_selected_translation")
                continue
            if original not in selected:
                selected.append(original)
        if selected:
            rows.append((meaning, selected))

    field = render_candidate(word, rows, result.matching_headwords)
    if unbolded_english_rows(field):
        issues.append("english_headword_not_boldable")
    record_issues(diki.resources, query, content, issues)
    return field, sorted(set(issues))


def record_issues(resources, query, content, issues):
    """Deduplicate structural diagnostics; do not persist raw HTML or translations."""
    if not issues:
        return
    details = {
        "event": "diki_sentence_example_edge_case",
        "query": query,
        "htmlDigest": hashlib.sha256(content).hexdigest() if isinstance(content, bytes) else None,
        "issues": sorted(set(issues)),
    }
    key = hashlib.sha256(json.dumps(details, sort_keys=True).encode()).hexdigest()
    directory = (
        logs_directory() if resources.root == diki_cache_directory() else resources.root / "logs"
    )
    try:
        with file_lock(resources.root / "cache.lock"), resources.db() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS sentence_example_diagnostics (id TEXT PRIMARY KEY)"
            )
            if db.execute(
                "SELECT 1 FROM sentence_example_diagnostics WHERE id=?", (key,)
            ).fetchone():
                return
            directory.mkdir(parents=True, exist_ok=True)
            with (directory / "diki-sentence-examples.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(
                    json.dumps(
                        {**details, "time": datetime.now(UTC).isoformat()}, ensure_ascii=False
                    )
                    + "\n"
                )
            db.execute("INSERT INTO sentence_example_diagnostics VALUES (?)", (key,))
    except (OSError, sqlite3.Error):
        logging.getLogger(__name__).exception("Could not write sentence-example diagnostic")
