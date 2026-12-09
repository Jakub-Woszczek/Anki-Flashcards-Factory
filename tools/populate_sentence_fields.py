"""Dry-run or apply verified sentence fields to eligible existing notes."""

import argparse
import hashlib
import json
import sys
from collections import Counter

from backend.note_contracts import NOTE_TYPES
from backend.settings import diki_cache_directory, load_environment
from external_apis.anki_connect import AnkiConnect
from tools.audit_sentence_coverage import audit_sentence_coverage


def build_plan(report):
    eligible, skipped = [], Counter()
    for detail in report["details"]:
        if detail.get("existingSentenceFieldPopulated"):
            skipped["already_populated"] += 1
        elif detail["status"] == "ready" and detail.get("candidateHtml"):
            eligible.append(detail)
        else:
            skipped[detail["status"]] += 1
    counts = Counter(item["model"] for item in eligible)
    return {
        "profile": report["profile"],
        "readOnly": True,
        "notesChecked": report["notesChecked"],
        "candidateWrites": len(eligible),
        "byModel": {model: counts[model] for model in NOTE_TYPES},
        "skipped": dict(sorted(skipped.items())),
    }, eligible


def _note_value(note, field):
    return note.get("fields", {}).get(field, {}).get("value")


def apply_plan(anki, report, eligible):
    profile = report["profile"]
    missing_models = report.get("modelsMissingSentencesField", [])
    if missing_models:
        raise RuntimeError(f"Sentence field is missing from models: {missing_models}")
    if anki.invoke("getActiveProfile") != profile:
        raise RuntimeError("Active Anki profile changed; no sentence fields were written")

    ids = [item["noteId"] for item in eligible]
    snapshots = anki.notes_info(ids)
    if anki.last_error or len(snapshots) != len(ids):
        raise RuntimeError(anki.last_error or "Could not reread all eligible notes; no writes made")
    by_id = {note.get("noteId"): note for note in snapshots}
    if set(by_id) != set(ids):
        raise RuntimeError("Eligible note inventory changed; no sentence fields were written")

    # Validate the entire candidate set before the first write.
    for item in eligible:
        note = by_id[item["noteId"]]
        if (
            note.get("modelName") != item["model"]
            or _note_value(note, "en_word") != item["en_word"]
            or hashlib.sha256((_note_value(note, "pl_translation") or "").encode()).hexdigest()
            != item["translationSha256"]
        ):
            raise RuntimeError(
                f"Note {item['noteId']} changed since the audit; no sentence fields were written"
            )
        current_sentences = _note_value(note, "sentences")
        if not isinstance(current_sentences, str) or current_sentences.strip():
            raise RuntimeError(
                f"Note {item['noteId']} no longer has an empty sentences field; no writes were made"
            )
    if anki.invoke("getActiveProfile") != profile:
        raise RuntimeError("Active Anki profile changed; no sentence fields were written")

    written = []
    for item in eligible:
        if anki.invoke("getActiveProfile") != profile:
            raise RuntimeError("Active Anki profile changed during sentence population")
        anki.update_note_fields(item["noteId"], {"sentences": item["candidateHtml"]})
        if anki.last_error:
            raise RuntimeError(
                f"Sentence update stopped at note {item['noteId']}: {anki.last_error}. "
                "Rerun the command; already populated notes are skipped."
            )
        written.append(item["noteId"])

    verified = anki.notes_info(written)
    if anki.last_error or len(verified) != len(written):
        raise RuntimeError(
            "Sentence fields were written, but batch read-back was incomplete; rerun to verify"
        )
    verified_by_id = {note.get("noteId"): note for note in verified}
    for item in eligible:
        note = verified_by_id.get(item["noteId"])
        if (
            not note
            or note.get("modelName") != item["model"]
            or _note_value(note, "en_word") != item["en_word"]
            or _note_value(note, "sentences") != item["candidateHtml"]
            or hashlib.sha256((_note_value(note, "pl_translation") or "").encode()).hexdigest()
            != item["translationSha256"]
        ):
            raise RuntimeError(
                f"Read-back verification failed for note {item['noteId']}; "
                "rerun to identify remaining eligible notes"
            )
    if anki.invoke("getActiveProfile") != profile:
        raise RuntimeError("Active Anki profile changed during sentence read-back")
    return len(written)


def run(anki, *, apply=False):
    report = audit_sentence_coverage(anki, diki_cache_directory())
    plan, eligible = build_plan(report)
    if apply:
        written = apply_plan(anki, report, eligible)
        return {**plan, "readOnly": False, "applied": True, "verifiedWrites": written}
    return {**plan, "applied": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write eligible empty sentence fields")
    args = parser.parse_args(argv)
    load_environment()
    try:
        result = run(AnkiConnect(), apply=args.apply)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"Sentence field population failed: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
