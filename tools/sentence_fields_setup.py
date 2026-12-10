"""Set up conditional, theme-aware sentence reveals on Anki vocabulary models."""

import argparse
import json
import re
import sys

from backend.note_contracts import NOTE_TYPES
from backend.settings import load_environment
from external_apis.anki_connect import AnkiConnect

MODEL_IMAGE = "Basic [reverse+audio+image]"
HINT_WRAPPER = '<div class="diki-sentence-hint">'
SENTENCE_HINT = (
    "{{#sentences}}<br>\n"
    + HINT_WRAPPER
    + '<span style="font-size:15px;">{{hint:sentences}}</span></div>\n{{/sentences}}'
)
HINT_PATTERN = re.compile(
    r"<br\s*/?>\s*(<span\b[^>]*>\s*\{\{hint:sentences\}\}\s*</span>)", re.IGNORECASE
)
SENTENCE_THEME_CSS = """
/* Diki sentence hint colors */
.diki-sentence-hint {
    --diki-sentence-label: #28613b;
    --diki-sentence-english: #234d84;
}
.nightMode .diki-sentence-hint,
.night_mode .diki-sentence-hint {
    --diki-sentence-label: #a9c9ad;
    --diki-sentence-english: #a9bfe0;
    --diki-sentence-polish: #ffffff;
}
.diki-sentence-hint b[style*="#a9c9ad"] {
    color: var(--diki-sentence-label) !important;
}
.diki-sentence-hint span[style*="#a9bfe0"] {
    color: var(--diki-sentence-english) !important;
}
.diki-sentence-hint i[style*="#ffffff"] {
    color: var(--diki-sentence-polish, inherit) !important;
}
""".strip()


def conditionalize_hint(template):
    """Keep the color scope and the reveal spacing inside the field condition."""
    conditional = "{{#sentences}}" in template and "{{/sentences}}" in template
    if conditional and HINT_WRAPPER in template:
        return template
    start, end = ("", "") if conditional else ("{{#sentences}}", "\n{{/sentences}}")
    updated, count = HINT_PATTERN.subn(
        lambda match: start + "<br>\n" + HINT_WRAPPER + match.group(1) + "</div>" + end,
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
            else:
                updated["Back"] = conditionalize_hint(updated["Back"])
        else:
            for side, value in updated.items():
                if isinstance(value, str) and "{{hint:sentences}}" in value:
                    updated[side] = conditionalize_hint(value)
        result[card_name] = updated
    return result


def desired_styling(css):
    if SENTENCE_THEME_CSS in css:
        return css
    return css + "\n\n" + SENTENCE_THEME_CSS if css else SENTENCE_THEME_CSS


def model_schema(anki, model):
    schema = anki.model_schema(model)
    if anki.last_error or not schema:
        raise ValueError(anki.last_error or f"Could not inspect model {model!r}")
    if (
        not isinstance(schema.get("fields"), list)
        or not schema.get("templates")
        or not isinstance(schema["templates"], dict)
        or not isinstance(schema.get("styling", {}).get("css"), str)
    ):
        raise ValueError(f"Incomplete Anki model schema for {model!r}")
    return schema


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
        schema = model_schema(anki, model)
        add_field = "sentences" not in schema["fields"]
        if add_field and model != MODEL_IMAGE:
            raise ValueError(f"Unexpected missing sentences field in {model!r}")
        templates = desired_templates(model, schema["templates"])
        css = schema["styling"]["css"]
        plan["models"][model] = {
            "addSentencesField": add_field,
            "updateTemplates": templates != schema["templates"],
            "updateStyling": desired_styling(css) != css,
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
            schema = model_schema(anki, model)
            templates = desired_templates(model, schema["templates"])
            anki.invoke(
                "updateModelTemplates",
                model={"name": model, "templates": templates},
            )
            if anki.last_error:
                raise ValueError(f"Could not update templates for {model!r}: {anki.last_error}")
        if changes["updateStyling"]:
            css = model_schema(anki, model)["styling"]["css"]
            anki.invoke("updateModelStyling", model={"name": model, "css": desired_styling(css)})
            if anki.last_error:
                raise ValueError(f"Could not update styling for {model!r}: {anki.last_error}")
        if anki.invoke("getActiveProfile") != profile:
            raise ValueError("Active Anki profile changed during setup")

    for model in NOTE_TYPES:
        schema = model_schema(anki, model)
        if "sentences" not in schema["fields"]:
            raise ValueError(f"Sentence field verification failed for {model!r}")
        if desired_templates(model, schema["templates"]) != schema["templates"]:
            raise ValueError(f"Conditional sentence-hint verification failed for {model!r}")
        css = schema["styling"]["css"]
        if desired_styling(css) != css:
            raise ValueError(f"Sentence color styling verification failed for {model!r}")
    return plan


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply", action="store_true", help="apply the model field, template, and styling changes"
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
