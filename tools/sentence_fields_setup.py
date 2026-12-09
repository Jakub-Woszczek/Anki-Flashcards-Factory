"""Safely add the sentence field/reveal to supported Anki vocabulary models."""

import argparse
import json
import re
import sys

from backend.note_contracts import NOTE_TYPES
from backend.settings import load_environment
from external_apis.anki_connect import AnkiConnect

MODEL_IMAGE = "Basic [reverse+audio+image]"
SENTENCE_HINT = (
    '{{#sentences}}<br>\n<span style="font-size:15px;">{{hint:sentences}}</span>\n{{/sentences}}'
)
HINT_PATTERN = re.compile(
    r"<br\s*/?>\s*(<span\b[^>]*>\s*\{\{hint:sentences\}\}\s*</span>)", re.IGNORECASE
)


def conditionalize_hint(template):
    """Make an existing hint conditional so empty fields leave no spacing."""
    if "{{#sentences}}" in template and "{{/sentences}}" in template:
        return template
    updated, count = HINT_PATTERN.subn(
        lambda match: "{{#sentences}}<br>\n" + match.group(1) + "\n{{/sentences}}",
        template,
        count=1,
    )
    if count != 1:
        raise ValueError("Could not safely locate the existing sentence hint in a card template")
    return updated


def desired_templates(model, templates):
    result = {}
    for card_name, sides in templates.items():
        if not isinstance(sides, dict) or not isinstance(sides.get("Back"), str):
            raise TypeError(f"Unexpected template layout in {model!r}/{card_name!r}")
        updated = dict(sides)
        if model == MODEL_IMAGE:
            if "{{hint:sentences}}" not in updated["Back"]:
                updated["Back"] += "\n" + SENTENCE_HINT + "\n"
            elif "{{#sentences}}" not in updated["Back"]:
                updated["Back"] = conditionalize_hint(updated["Back"])
        else:
            for side, value in updated.items():
                if isinstance(value, str) and "{{hint:sentences}}" in value:
                    updated[side] = conditionalize_hint(value)
        result[card_name] = updated
    return result


def setup(anki, *, apply=False):
    profile = anki.invoke("getActiveProfile")
    if anki.last_error or not isinstance(profile, str) or not profile:
        raise ValueError(anki.last_error or "Anki did not identify the active profile")
    models = anki.invoke("modelNames")
    if anki.last_error or not isinstance(models, list):
        raise ValueError(anki.last_error or "Could not read Anki note types")
    missing_models = set(NOTE_TYPES) - set(models)
    if missing_models:
        raise ValueError(f"Required note types are missing: {sorted(missing_models)}")

    plan = {"profile": profile, "applied": apply, "models": {}}
    for model in NOTE_TYPES:
        schema = anki.model_schema(model)
        if anki.last_error or not schema:
            raise ValueError(anki.last_error or f"Could not inspect model {model!r}")
        fields = schema["fields"]
        if not isinstance(fields, list) or not isinstance(schema.get("templates"), dict):
            raise TypeError(f"Invalid Anki model schema for {model!r}")
        add_field = "sentences" not in fields
        if add_field and model != MODEL_IMAGE:
            raise ValueError(f"Unexpected missing sentences field in {model!r}")
        proposed = desired_templates(model, schema["templates"])
        plan["models"][model] = {
            "addSentencesField": add_field,
            "updateTemplates": proposed != schema["templates"],
        }

    if anki.invoke("getActiveProfile") != profile:
        raise ValueError("Active Anki profile changed during setup")
    if not apply:
        return plan

    for model, changes in plan["models"].items():
        if changes["addSentencesField"]:
            anki.invoke("modelFieldAdd", modelName=model, fieldName="sentences")
            if anki.last_error:
                raise ValueError(f"Could not add sentences to {model!r}: {anki.last_error}")
        if changes["updateTemplates"]:
            schema = anki.model_schema(model)
            if anki.last_error or not schema:
                raise ValueError(anki.last_error or f"Could not reread model {model!r}")
            templates = desired_templates(model, schema["templates"])
            anki.invoke(
                "updateModelTemplates",
                model={"name": model, "templates": templates},
            )
            if anki.last_error:
                raise ValueError(f"Could not update templates for {model!r}: {anki.last_error}")
        if anki.invoke("getActiveProfile") != profile:
            raise ValueError("Active Anki profile changed during setup")

    for model in NOTE_TYPES:
        schema = anki.model_schema(model)
        if anki.last_error or not schema or "sentences" not in schema["fields"]:
            raise ValueError(f"Sentence field verification failed for {model!r}")
        if desired_templates(model, schema["templates"]) != schema["templates"]:
            raise ValueError(f"Conditional sentence-hint verification failed for {model!r}")
    return plan


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply", action="store_true", help="apply the model field/template changes"
    )
    args = parser.parse_args(argv)
    load_environment()
    try:
        result = setup(AnkiConnect(), apply=args.apply)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"Sentence model setup failed: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
