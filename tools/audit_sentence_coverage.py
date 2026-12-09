"""Read-only report of Diki examples recoverable for existing Anki notes."""

import argparse
import html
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
from tools.audit_polish_compatibility import _field_groups, _parse_group


def _read_notes(api):
    profile = api.invoke("getActiveProfile")
    if not isinstance(profile, str) or not profile:
        raise RuntimeError(api.last_error or "Anki did not identify the active profile")
    notes, seen = [], set()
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
                fields = record.get("fields", {})
                notes.append(
                    {
                        "noteId": record["noteId"],
                        "model": model,
                        "word": fields.get("en_word", {}).get("value"),
                        "translation": fields.get("pl_translation", {}).get("value", ""),
                        "sentences": fields.get("sentences", {}).get("value", ""),
                    }
                )
    if api.invoke("getActiveProfile") != profile:
        raise RuntimeError("Active Anki profile changed during the report")
    return profile, notes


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


_PLACEHOLDERS = {
    "sb",
    "sb's",
    "somebody",
    "somebody's",
    "someone",
    "someone's",
    "sth",
    "sth's",
    "something",
    "something's",
}
_PHRASAL_PARTICLES = {
    "about",
    "after",
    "around",
    "away",
    "back",
    "down",
    "in",
    "off",
    "on",
    "out",
    "over",
    "through",
    "up",
}


def _regular_forms(word, *, plural_only=False):
    """Return exact, plural, -ing and -ed spellings for one lexical head."""
    forms = [word]
    lower = word.lower()
    consonant_y = len(lower) > 1 and lower.endswith("y") and lower[-2] not in "aeiou"
    if consonant_y:
        plural = word[:-1] + "ies"
    elif lower.endswith(("s", "x", "z", "ch", "sh")):
        plural = word + "es"
    else:
        plural = word + "s"
    forms.append(plural)

    if plural_only:
        return list(dict.fromkeys(forms))

    if lower.endswith("ie"):
        forms.append(word[:-2] + "ying")
    elif lower.endswith("e") and not lower.endswith(("ee", "ye", "oe")):
        forms.append(word[:-1] + "ing")
    elif _is_cvc(lower):
        forms.append(word + word[-1] + "ing")
    else:
        forms.append(word + "ing")

    if consonant_y:
        forms.append(word[:-1] + "ied")
    elif lower.endswith("e"):
        forms.append(word + "d")
    elif _is_cvc(lower):
        forms.append(word + word[-1] + "ed")
    else:
        forms.append(word + "ed")
    return list(dict.fromkeys(form for form in forms if form))


def _headword_forms(headword):
    """Inflect the first lexical word in recognizable phrases, not phrase endings."""
    words = headword.split()
    if len(words) == 1:
        return _regular_forms(headword)
    if "of" in words:
        # Keep the whole complement fixed: "nuggets of wisdom", never
        # "nugget of wisdoms".
        inflected = _regular_forms(words[0], plural_only=True)
    elif any(word.casefold() in _PLACEHOLDERS for word in words) or (
        len(words) > 1 and words[1].casefold() in _PHRASAL_PARTICLES
    ):
        inflected = _regular_forms(words[0])
    else:
        return [headword]
    return list(dict.fromkeys(" ".join([form, *words[1:]]) for form in inflected))


def _phrase_regex(form):
    """Match a phrase but bold only its inflected lexical head."""
    words = form.split()
    head = re.escape(words[0])
    suffix = ""
    for word in words[1:]:
        if word.casefold() in _PLACEHOLDERS:
            # Placeholders may be absent from examples or realized as a short
            # pronoun/object phrase; all surrounding phrase words stay anchored.
            suffix += r"(?:\s+[\w'-]+(?:\s+[\w'-]+){0,3})?"
        else:
            suffix += r"\s+" + re.escape(word)
    if not suffix:
        return r"(?<![\w'-])" + head + r"(?![\w'-])"
    return r"(?<![\w'-])" + head + r"(?=" + suffix + r"(?![\w'-]))"


def _is_cvc(word):
    """Whether a final consonant-vowel-consonant can take a doubled suffix."""
    return (
        len(word) >= 3
        and word[-1] not in "aeiouwxy"
        and word[-2] in "aeiou"
        and word[-3] not in "aeiou"
    )


def _bold_headword(english, headwords):
    """Try primary then Diki alternative headwords and their regular inflections."""
    for headword, case_sensitive in headwords:
        for form in _headword_forms(headword):
            pattern = re.compile(
                _phrase_regex(form),
                0 if case_sensitive else re.IGNORECASE,
            )
            if pattern.search(english):
                return pattern.sub(lambda match: f"<b>{html.escape(match.group(0))}</b>", english)
    return html.escape(english)


def render_candidate(word, rows, matching_headwords=()):
    """Render the approved styling; return an empty field when no row has an example."""
    blocks = []
    primary_case_sensitive = next(
        (
            item.get("caseSensitive", False)
            for item in matching_headwords
            if isinstance(item, dict) and item.get("word") == word
        ),
        False,
    )
    headwords = [(word, primary_case_sensitive)]
    headwords.extend(
        (item["word"], item.get("caseSensitive", False))
        for item in matching_headwords
        if isinstance(item, dict) and isinstance(item.get("word"), str)
    )
    unique_headwords = []
    seen_headwords = set()
    for headword, case_sensitive in headwords:
        identity = (headword if case_sensitive else headword.casefold(), case_sensitive)
        if identity not in seen_headwords:
            seen_headwords.add(identity)
            unique_headwords.append((headword, case_sensitive))
    for meaning, translations in rows:
        examples = meaning.get("examples", [])
        if not examples:
            continue
        example = examples[0]
        english = example.get("english", "").strip()
        if not english:
            continue
        polish = example.get("polish", "").strip()
        label = ", ".join(translations)
        highlighted = _bold_headword(english, unique_headwords)
        block = (
            '<div><b style="color:#a9c9ad;">'
            + html.escape(label)
            + '</b><br><span style="color:#a9bfe0;">'
            + highlighted
            + "</span>"
        )
        if polish:
            block += '<br><i style="color:#ffffff;">' + html.escape(polish) + "</i>"
        blocks.append(block + "</div>")
    return '<div style="font-size:66.666%;">' + "<br>".join(blocks) + "</div>" if blocks else ""


def _unbolded_english_rows(candidate_html):
    soup = BeautifulSoup(candidate_html, "html.parser")
    return sum(
        1 for sentence in soup.select('span[style*="#a9bfe0"]') if sentence.find("b") is None
    )


def audit_sentence_coverage(api, cache_root):
    profile, notes = _read_notes(api)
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
            detail = {
                "noteId": note["noteId"],
                "model": note["model"],
                "en_word": word,
                "status": None,
                "selectedRows": 0,
                "sentenceRows": 0,
                "unboldedSentenceRows": 0,
                "existingSentenceFieldPopulated": bool(note["sentences"].strip())
                if isinstance(note["sentences"], str)
                else False,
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
                                detail["sentenceRows"] = detail["candidateHtml"].count(
                                    '<div><b style="color:#a9c9ad;">'
                                )
                                detail["unboldedSentenceRows"] = _unbolded_english_rows(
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
            "categories": dict(sorted(model_categories.items())),
        }
    return {
        "profile": profile,
        "readOnly": True,
        "notesChecked": len(notes),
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
        "byModel": by_model,
        "categories": dict(sorted(categories.items())),
        "details": details,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Read-only estimate of existing-note example-sentence coverage"
    )
    parser.add_argument(
        "--details",
        action="store_true",
        help="include per-note status and candidate HTML in the JSON output",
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
