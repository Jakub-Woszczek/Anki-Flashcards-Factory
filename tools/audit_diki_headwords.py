"""Read-only Diki headword audit: python -m tools.audit_diki_headwords."""

import argparse
import hashlib
import json
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path

from backend.note_contracts import NOTE_TYPES, parse_en_word
from backend.settings import diki_cache_directory, load_environment
from external_apis.anki_connect import AnkiConnect
from external_apis.diki_api import resolve_lookup
from external_apis.diki_inventory import export_inventory
from external_apis.diki_resources import normalize_word


def _read_only_db(path: Path):
    if not path.is_file():
        raise RuntimeError(f"Diki cache database is missing: {path}")
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def _verified_html(root: Path, source_word: str, digest: str | None) -> bytes | None:
    if not digest:
        return None
    key = hashlib.sha256(source_word.encode()).hexdigest()
    path = root / "html" / f"{key}.html"
    try:
        content = path.read_bytes()
    except OSError:
        return None
    return content if hashlib.sha256(content).hexdigest() == digest else None


def _cached_html(root: Path, word: str, db: sqlite3.Connection) -> list[bytes]:
    word = normalize_word(word)
    rows = db.execute(
        "SELECT word,digest FROM resources WHERE kind='html' AND state='ready'",
    ).fetchall()
    matching = [row for row in rows if row[0] == word]
    if not matching:
        # A previous query can be the retained source for a Diki-resolved
        # headword, for example lowercase `irl` -> exact-case `IRL`. Reuse such
        # source only when current parsing confirms the note's exact headword.
        matching = [row for row in rows if row[0].casefold() == word.casefold()]
    content_by_digest = {}
    for source_word, digest in matching:
        content = _verified_html(root, source_word, digest)
        if content is not None:
            content_by_digest[digest] = content
    return list(content_by_digest.values())


def audit_headwords(api, cache_root: Path, sample_size=20):
    """Compare current-parser headword resolution with live Anki en_word values."""
    inventory = export_inventory(api)
    report = {
        "profile": inventory["profile"],
        "note_types": list(NOTE_TYPES),
        "checked": 0,
        "genuine_headword": 0,
        "percent": 0.0,
        "categories": Counter(),
        "samples": [],
    }
    db_path = cache_root / "index.sqlite3"
    # Connect read-only so the audit cannot initialize, migrate, or otherwise
    # update the personal cache.
    with closing(_read_only_db(db_path)) as db:
        for note in inventory["notes"]:
            report["checked"] += 1
            word = note.get("word")
            reason = None
            category = "not_headword"
            resolved = None
            try:
                word = parse_en_word(word)
                normalize_word(word)
            except ValueError as error:
                category = "invalid_en_word"
                reason = str(error)
            else:
                cached_pages = _cached_html(cache_root, word, db)
                if not cached_pages:
                    category = "missing_or_unusable_html"
                    reason = "No integrity-verified local Diki HTML for this en_word"
                else:
                    resolved_heads = {
                        resolve_lookup(content.decode("utf-8", errors="replace"), word).word
                        for content in cached_pages
                    }
                    resolved = next((head for head in resolved_heads if head == word), None)
                    if resolved == word:
                        category = "genuine_headword"
                        report["genuine_headword"] += 1
                    elif not any(resolved_heads):
                        category = "unresolved"
                        reason = "Current parser found no unambiguous English→Polish entry"
                    else:
                        resolved = next((head for head in resolved_heads if head), None)
                        reason = f"Current parser resolves this value to {resolved!r}"
            report["categories"][category] += 1
            if category != "genuine_headword" and len(report["samples"]) < sample_size:
                report["samples"].append(
                    {
                        "note_id": note["noteId"],
                        "note_type": note["model"],
                        "en_word": word,
                        "category": category,
                        "parser_headword": resolved,
                        "reason": reason,
                    }
                )
    report["percent"] = (
        round(100 * report["genuine_headword"] / report["checked"], 1) if report["checked"] else 0.0
    )
    report["categories"] = dict(report["categories"])
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Audit Anki en_word values against current Diki headword parsing"
    )
    parser.add_argument(
        "--sample-size", type=int, default=20, help="Maximum non-matching notes to display"
    )
    args = parser.parse_args(argv)
    if args.sample_size < 0:
        parser.error("sample-size must be nonnegative")
    load_environment()
    try:
        cache_root = diki_cache_directory()
        report = audit_headwords(AnkiConnect(), cache_root, args.sample_size)
    except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
        print(f"Audit failed: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["genuine_headword"] != report["checked"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
