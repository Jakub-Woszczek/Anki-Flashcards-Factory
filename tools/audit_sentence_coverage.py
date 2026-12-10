"""Read-only audit of Diki example coverage and stored sentence compatibility."""

import argparse
import hashlib
import json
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
from external_apis.diki_sentence_examples import render_candidate, unbolded_english_rows
from tools.audit_diki_headwords import _cached_html, _read_only_db
from tools.audit_polish_compatibility import _field_groups, _parse_group

TEST_DECK = "English::test"


def _read_notes(api):
    profile = api.invoke("getActiveProfile")
    if not isinstance(profile, str) or not profile:
        raise RuntimeError(api.last_error or "Anki did not identify the active profile")
    test_cards = api.invoke("findCards", query="deck:" + json.dumps(TEST_DECK))
    if not isinstance(test_cards, list) or any(
        type(card_id) is not int or card_id <= 0 for card_id in test_cards
    ):
        raise RuntimeError(api.last_error or "Could not identify cards in the test deck")
    test_card_ids = set(test_cards)
    notes, seen, skipped_test_notes = [], set(), 0
    for model in NOTE_TYPES:
        ids = api.invoke("findNotes", query="note:" + json.dumps(model))
        if (
            not isinstance(ids, list)
            or any(type(note_id) is not int or note_id <= 0 for note_id in ids)
            or len(set(ids)) != len(ids)
            or seen.intersection(ids)
        ):
            raise RuntimeError("Invalid or changing note inventory; report stopped")
        seen.update(ids)
        for start in range(0, len(ids), 250):
            batch = ids[start : start + 250]
            records = api.invoke("notesInfo", notes=batch)
            if (
                not isinstance(records, list)
                or len(records) != len(batch)
                or {item.get("noteId") for item in records} != set(batch)
            ):
                raise RuntimeError("Incomplete Anki note read; report stopped")
            for record in records:
                if record.get("modelName") != model:
                    raise RuntimeError("A note changed type during the report; rerun it")
                cards = record.get("cards")
                if not isinstance(cards, list) or any(
                    type(card_id) is not int or card_id <= 0 for card_id in cards
                ):
                    raise RuntimeError("Incomplete Anki card inventory; report stopped")
                if cards and test_card_ids.issuperset(cards):
                    skipped_test_notes += 1
                    continue
                fields = record.get("fields", {})
                notes.append(
                    {
                        "noteId": record["noteId"],
                        "model": model,
                        "word": fields.get("en_word", {}).get("value"),
                        "translation": fields.get("pl_translation", {}).get("value", ""),
                        "sentences": fields.get("sentences", {}).get("value"),
                    }
                )
    if api.invoke("getActiveProfile") != profile:
        raise RuntimeError("Active Anki profile changed during the report")
    return profile, notes, skipped_test_notes


def _select_translations(value, meanings):
    """Recover exact saved translations, reporting ambiguity instead of guessing."""
    groups = _field_groups(value)
    if not groups:
        return [], "empty_translation"
    available = {text for meaning in meanings for text in meaning["translations"]}
    selected = []
    for group in groups:
        parses = _parse_group(group, available)
        if not parses:
            return [], "unmatched_translation"
        if len(parses) != 1:
            return [], "ambiguous_translation_parse"
        selected.extend(parses[0])
    return selected, None


def _resolve_selected_rows(selected, meanings):
    by_translation = {}
    for index, meaning in enumerate(meanings):
        for translation in meaning["translations"]:
            by_translation.setdefault(translation, []).append(index)

    rows, first_row_fallbacks = {}, []
    for translation in selected:
        candidates = by_translation.get(translation, [])
        if not candidates:
            return [], "unmatched_translation"
        if len(candidates) > 1:
            first_row_fallbacks.append(translation)
        # The owner chose the first source-order Diki row when a saved translation
        # appears in several rows and the historical note did not retain row identity.
        index = candidates[0]
        rows.setdefault(index, [])
        if translation not in rows[index]:
            rows[index].append(translation)
    return (
        [(meanings[index], translations) for index, translations in rows.items()],
        first_row_fallbacks,
    )


def _sentence_content(value):
    """Read text and structure without the renderer's decorative markup."""
    fragment = BeautifulSoup(value.strip(), "html.parser")
    for tag in fragment.find_all(["div", "br", "b", "strong", "span", "i", "em"]):
        style = tag.get("style")
        if isinstance(style, str) and all(
            declaration.partition(":")[0].strip().lower() in {"color", "font-size"}
            for declaration in style.split(";")
            if declaration.strip()
        ):
            del tag.attrs["style"]
        if tag.name == "strong":
            tag.name = "b"
        elif tag.name in {"span", "i", "em"} and not tag.attrs:
            tag.unwrap()
    return fragment.decode()


def compare_sentence_field(stored, regenerated=None):
    """Check populated fields against the current renderer's text and structure."""
    if isinstance(stored, str) and not stored.strip():
        return "skipped_empty"
    if not isinstance(stored, str) or not isinstance(regenerated, str):
        return "unverifiable"
    if stored == regenerated or _sentence_content(stored) == _sentence_content(regenerated):
        return "match"
    return "mismatch"


def audit_sentence_coverage(api, cache_root):
    profile, notes, skipped_test_notes = _read_notes(api)
    model_fields = {}
    for model in NOTE_TYPES:
        schema = api.model_schema(model)
        if not schema or not isinstance(schema.get("fields"), list):
            raise RuntimeError(api.last_error or f"Could not inspect model {model!r}")
        model_fields[model] = schema["fields"]
    categories = Counter()
    details = []
    html_db_path = cache_root / "index.sqlite3"

    with closing(_read_only_db(html_db_path)) as db:

        @cache
        def cached_pages(word):
            return _cached_html(cache_root, word, db)

        for note in notes:
            word = note["word"]
            stored = note["sentences"]
            detail = {
                "noteId": note["noteId"],
                "model": note["model"],
                "en_word": word,
                "translationSha256": hashlib.sha256(
                    (note["translation"] if isinstance(note["translation"], str) else "").encode()
                ).hexdigest(),
                "status": None,
                "selectedRows": 0,
                "sentenceRows": 0,
                "unboldedSentenceRows": 0,
                "existingSentenceFieldPopulated": isinstance(stored, str) and bool(stored.strip()),
                "sentenceFieldCompatibility": compare_sentence_field(stored),
                "storedSentenceHtml": stored,
                "candidateHtml": "",
            }
            if not isinstance(word, str):
                detail["status"] = "invalid_english"
            else:
                try:
                    normalize_word(word)
                except ValueError:
                    detail["status"] = "invalid_english"
                else:
                    pages = cached_pages(word)
                    if not pages:
                        detail["status"] = "missing_or_unusable_html"
                    else:
                        meanings = []
                        matching_headwords = []
                        for content in pages:
                            lookup = resolve_lookup(content.decode("utf-8", errors="replace"), word)
                            if lookup.word == word:
                                meanings.extend(lookup.meanings)
                                matching_headwords.extend(lookup.matching_headwords)
                        if not meanings:
                            detail["status"] = "unresolved_diki"
                        elif not isinstance(note["translation"], str):
                            detail["status"] = "invalid_translation_field"
                        else:
                            selected, error = _select_translations(note["translation"], meanings)
                            rows, first_row_fallbacks = (
                                _resolve_selected_rows(selected, meanings)
                                if error is None
                                else ([], error)
                            )
                            if isinstance(first_row_fallbacks, str):
                                detail["status"] = first_row_fallbacks
                            else:
                                detail["firstRowFallbacks"] = list(
                                    dict.fromkeys(first_row_fallbacks)
                                )
                                detail["selectedRows"] = len(rows)
                                detail["candidateHtml"] = render_candidate(
                                    word, rows, matching_headwords
                                )
                                if (
                                    detail["existingSentenceFieldPopulated"]
                                    and "sentences" in model_fields[note["model"]]
                                ):
                                    detail["sentenceFieldCompatibility"] = compare_sentence_field(
                                        stored, detail["candidateHtml"]
                                    )
                                    detail["sentenceHtmlExactMatch"] = (
                                        stored == detail["candidateHtml"]
                                    )
                                detail["sentenceRows"] = detail["candidateHtml"].count(
                                    '<div><b style="color:#a9c9ad;">'
                                )
                                detail["unboldedSentenceRows"] = unbolded_english_rows(
                                    detail["candidateHtml"]
                                )
                                if not detail["sentenceRows"]:
                                    detail["status"] = "no_selected_row_example"
                                elif detail["unboldedSentenceRows"]:
                                    detail["status"] = "headword_not_in_all_examples"
                                else:
                                    detail["status"] = "ready"
            categories[detail["status"]] += 1
            details.append(detail)

    if api.invoke("getActiveProfile") != profile:
        raise RuntimeError("Active Anki profile changed during the report")
    ready = categories["ready"]
    candidates = ready + categories["headword_not_in_all_examples"]
    sentence_compatibility = Counter(detail["sentenceFieldCompatibility"] for detail in details)
    by_model = {}
    for model in NOTE_TYPES:
        model_details = [detail for detail in details if detail["model"] == model]
        model_categories = Counter(detail["status"] for detail in model_details)
        model_candidates = (
            model_categories["ready"] + model_categories["headword_not_in_all_examples"]
        )
        by_model[model] = {
            "notesChecked": len(model_details),
            "notesWithSentenceCandidates": model_candidates,
            "percentOfModel": round(100 * model_candidates / len(model_details), 1)
            if model_details
            else 0.0,
            "fullyFormattedCandidates": model_categories["ready"],
            "sentenceFieldCompatibility": dict(
                sorted(
                    Counter(
                        detail["sentenceFieldCompatibility"] for detail in model_details
                    ).items()
                )
            ),
            "categories": dict(sorted(model_categories.items())),
        }
    return {
        "profile": profile,
        "readOnly": True,
        "notesChecked": len(notes),
        "notesSkippedTestDeck": skipped_test_notes,
        "modelFields": model_fields,
        "modelsMissingSentencesField": [
            model for model, fields in model_fields.items() if "sentences" not in fields
        ],
        "notesWithSentenceCandidates": candidates,
        "percentOfAllNotes": round(100 * candidates / len(notes), 1) if notes else 0.0,
        "fullyFormattedCandidates": ready,
        "notesUsingFirstMatchingDikiRow": sum(
            bool(detail.get("firstRowFallbacks")) for detail in details
        ),
        "notesWithExistingSentenceField": sum(
            detail["existingSentenceFieldPopulated"] for detail in details
        ),
        "sentenceFieldCompatibility": dict(sorted(sentence_compatibility.items())),
        "byModel": by_model,
        "categories": dict(sorted(categories.items())),
        "details": details,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Read-only audit of Diki example coverage and stored sentence compatibility"
    )
    parser.add_argument(
        "--details",
        action="store_true",
        help="include per-note status, stored sentence HTML, and candidate HTML",
    )
    args = parser.parse_args(argv)
    load_environment()
    try:
        report = audit_sentence_coverage(AnkiConnect(), diki_cache_directory())
    except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
        print(f"Sentence coverage report failed: {error}", file=sys.stderr)
        return 2
    if not args.details:
        report.pop("details")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
