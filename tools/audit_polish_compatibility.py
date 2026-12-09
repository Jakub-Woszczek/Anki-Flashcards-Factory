"""Best-effort read-only Polish check: python -m tools.audit_polish_compatibility."""

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from functools import cache

from bs4 import BeautifulSoup

from backend.note_contracts import NOTE_TYPES
from backend.settings import diki_cache_directory, load_environment
from external_apis.anki_connect import AnkiConnect
from external_apis.diki_api import resolve_lookup
from external_apis.diki_resources import normalize_word
from tools.audit_diki_headwords import _cached_html, _read_only_db

BREAK_TOKEN = "\ue000DIKI_BREAK\ue001"


def _plain_group(value: str) -> str:
    return " ".join(value.replace("\xa0", " ").split())


def _field_groups(value: str) -> list[str]:
    soup = BeautifulSoup(value, "html.parser")
    for line_break in soup.find_all("br"):
        line_break.replace_with(BREAK_TOKEN)
    text = soup.get_text(" ", strip=True)
    return [group for part in text.split(BREAK_TOKEN) if (group := _plain_group(part))]


def _parse_group(group: str, available: set[str]) -> list[tuple[str, ...]]:
    """Find exact current Diki strings joined by the app's comma-space separator."""
    options = tuple(sorted(available, key=len, reverse=True))

    @cache
    def parse(position: int) -> tuple[tuple[str, ...], ...]:
        if position == len(group):
            return ((),)
        results = []
        for option in options:
            if not group.startswith(option, position):
                continue
            end = position + len(option)
            if end == len(group):
                results.append((option,))
            elif group.startswith(", ", end):
                results.extend((option, *remaining) for remaining in parse(end + 2))
            if len(results) >= 2:
                return tuple(dict.fromkeys(results[:2]))
        return tuple(dict.fromkeys(results))

    return list(parse(0))


def compare_translation_field(value: str, extracted: list[str]) -> dict:
    groups = _field_groups(value)
    if not groups:
        return {"category": "empty_translation", "matched": [], "ambiguous": False}
    available = {
        _plain_group(translation) for translation in extracted if _plain_group(translation)
    }
    if not available:
        return {"category": "no_diki_translations", "matched": [], "ambiguous": False}

    parses = [_parse_group(group, available) for group in groups]
    if all(parses):
        chosen = [group_parses[0] for group_parses in parses]
        ambiguous = any(len(group_parses) > 1 for group_parses in parses)
        return {
            "category": "ambiguous_match" if ambiguous else "complete_match",
            "matched": [item for parsed in chosen for item in parsed],
            "ambiguous": ambiguous,
        }

    comma_parts = [_plain_group(part) for group in groups for part in re.split(r",\s*", group)]
    matched = [part for part in comma_parts if part in available]
    return {
        "category": "partial_match" if matched else "no_match",
        "matched": matched,
        "ambiguous": False,
    }


def _read_notes(api):
    def read(action, **params):
        result = api.invoke(action, **params)
        if result is None:
            raise RuntimeError(api.last_error or f"AnkiConnect returned no result for {action}")
        return result

    profile = read("getActiveProfile")
    notes = []
    seen = set()
    for model in NOTE_TYPES:
        ids = read("findNotes", query="note:" + json.dumps(model))
        if not isinstance(ids, list) or any(type(note_id) is not int for note_id in ids):
            raise RuntimeError("Invalid Anki note ID response; audit stopped")
        if seen.intersection(ids):
            raise RuntimeError("Overlapping note-type inventory; audit stopped")
        seen.update(ids)
        for start in range(0, len(ids), 250):
            batch = ids[start : start + 250]
            records = read("notesInfo", notes=batch)
            if len(records) != len(batch) or {item.get("noteId") for item in records} != set(batch):
                raise RuntimeError("Incomplete notesInfo response; audit stopped")
            for record in records:
                if record.get("modelName") != model:
                    raise RuntimeError("A note changed type during the audit; rerun it")
                fields = record.get("fields", {})
                notes.append(
                    {
                        "noteId": record["noteId"],
                        "model": model,
                        "word": fields.get("en_word", {}).get("value"),
                        "translation": fields.get("pl_translation", {}).get("value", ""),
                    }
                )
    if read("getActiveProfile") != profile:
        raise RuntimeError("Active Anki profile changed during the audit")
    return profile, notes


def audit_polish(api, cache_root, *, sample_size=10):
    profile, notes = _read_notes(api)
    notes.sort(key=lambda note: note["noteId"], reverse=True)
    remaining = notes[sample_size:]
    counts = Counter()
    sample_results = []
    nonmatch_samples = []
    html_db_path = cache_root / "index.sqlite3"

    with closing(_read_only_db(html_db_path)) as db:
        for index, note in enumerate(notes):
            word = note["word"]
            if not isinstance(word, str):
                result = {"category": "invalid_english", "matched": [], "ambiguous": False}
            else:
                try:
                    normalize_word(word)
                except ValueError:
                    result = {"category": "invalid_english", "matched": [], "ambiguous": False}
                else:
                    pages = _cached_html(cache_root, word, db)
                    extracted = []
                    for content in pages:
                        lookup = resolve_lookup(content.decode("utf-8", errors="replace"), word)
                        if lookup.word == word:
                            extracted.extend(
                                translation
                                for meaning in lookup.meanings
                                for translation in meaning["translations"]
                            )
                    if not pages:
                        result = {
                            "category": "missing_or_unusable_html",
                            "matched": [],
                            "ambiguous": False,
                        }
                    elif not extracted:
                        result = {"category": "unresolved_diki", "matched": [], "ambiguous": False}
                    elif not isinstance(note["translation"], str):
                        result = {
                            "category": "invalid_translation_field",
                            "matched": [],
                            "ambiguous": False,
                        }
                    else:
                        result = compare_translation_field(note["translation"], extracted)
            counts[result["category"]] += 1
            note_result = {
                "noteId": note["noteId"],
                "model": note["model"],
                "en_word": word,
                "pl_translation": note["translation"],
                **result,
            }
            if index < sample_size:
                sample_results.append(note_result)
            elif result["category"] != "complete_match" and len(nonmatch_samples) < sample_size:
                nonmatch_samples.append(note_result)

    remaining_counts = Counter(counts)
    for result in sample_results:
        remaining_counts[result["category"]] -= 1
    remaining_total = len(remaining)
    exact_count = remaining_counts["complete_match"]
    return {
        "profile": profile,
        "noteTypes": list(NOTE_TYPES),
        "selection": "10 highest Anki note IDs as recent-addition proxy",
        "recentSample": sample_results,
        "remaining": {
            "checked": remaining_total,
            "completeMatch": exact_count,
            "completeMatchPercent": round(100 * exact_count / remaining_total, 1)
            if remaining_total
            else 0.0,
            "categories": {
                category: {
                    "count": count,
                    "percent": round(100 * count / remaining_total, 1) if remaining_total else 0.0,
                }
                for category, count in remaining_counts.items()
                if count > 0
            },
            "nonmatchSamples": nonmatch_samples,
        },
        "allNotesCategories": dict(counts),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Best-effort read-only comparison of Anki Polish fields with retained Diki HTML"
    )
    parser.add_argument("--sample-size", type=int, default=10)
    args = parser.parse_args(argv)
    if args.sample_size < 0:
        parser.error("sample-size must be nonnegative")
    load_environment()
    try:
        report = audit_polish(AnkiConnect(), diki_cache_directory(), sample_size=args.sample_size)
    except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
        print(f"Audit failed: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
