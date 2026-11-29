"""Create the approved verb vocabulary model/deck, without migrating any notes."""

import argparse
import json
import re
import sqlite3
from contextlib import closing

from backend.routing import NORMAL_MODEL, DeckRouting
from backend.settings import load_environment
from backend.verb_forms import DECK, MODEL
from external_apis.anki_connect import AnkiConnect

VERB_FORMS_HINT_CSS = """
.verb-forms-hint > summary {
    color: #228b22;
    cursor: pointer;
}
.verb-forms-hint-content {
    margin-top: 0.5em;
}
.verb-form-player audio {
    display: none;
}
.verb-form-play {
    font: inherit;
    line-height: 1;
    width: 1.6em;
    height: 1.6em;
    padding: 0;
    border: 1px solid currentColor;
    border-radius: 50%;
    background: transparent;
    color: #228b22;
    cursor: pointer;
    vertical-align: middle;
}
"""

VERB_FORMS_GRID_CSS = """
.verb-forms-grid {
    border-collapse: collapse;
    table-layout: fixed;
    width: 100%;
    max-width: 34em;
    margin: 0 auto;
    font-size: inherit;
    text-align: left;
}
.verb-forms-grid th,
.verb-forms-grid td {
    border: 1px solid #b9c9be;
    padding: 0.45em 0.6em;
    vertical-align: top;
    overflow-wrap: anywhere;
}
.verb-forms-grid th:first-child {
    width: 27%;
}
.verb-forms-grid thead th {
    background: rgba(34, 139, 34, 0.07);
    text-align: center;
}
.verb-form-variant {
    display: block;
}
"""

VERB_FORMS_CSS = (
    """
.verb-forms {
    font-size: 70%;
    line-height: 1.4;
    margin-top: 0.4em;
}
.verb-form-label {
    font-weight: 700;
    color: #228b22;
}
.verb-forms .replay-button svg {
    width: 1.25em;
    height: 1.25em;
}
"""
    + VERB_FORMS_GRID_CSS
    + VERB_FORMS_HINT_CSS
)


def model_definition(base):
    block = (
        '{{en_word}}\n<div class="audio">{{audio_en}}</div>\n'
        '{{#verb_forms}}<div class="verb-forms">{{verb_forms}}</div>{{/verb_forms}}'
    )

    def layout(value):
        if "{{en_word}}" in value:
            # Retain the original word container so 70% inherits its font size.
            # Move the main audio into it, ahead of the smaller forms block.
            value = re.sub(
                r"""<div\b[^>]*\bclass=["']audio["'][^>]*>\s*\{\{audio_en\}\}\s*</div>""",
                "",
                value,
            )
            value = value.replace("{{audio_en}}", "").replace("{{en_word}}", block)
        return value.replace(
            "{{pl_translation}}", "{{#image}}{{image}}<br>{{/image}}{{pl_translation}}"
        )

    templates = []
    for name, template in base["templates"].items():
        templates.append(
            {
                "Name": name,
                **{side: layout(value) for side, value in template.items()},
            }
        )
    return {
        "modelName": MODEL,
        "inOrderFields": [*base["fields"], "verb_forms", "image"],
        "css": base["styling"]["css"] + "\n" + VERB_FORMS_CSS,
        "isCloze": False,
        "cardTemplates": templates,
    }


def setup(anki, routing, *, apply=False):
    def invoke(action, **params):
        result = anki.invoke(action, **params)
        if anki.last_error:
            raise ValueError(anki.last_error)
        return result

    profile = invoke("getActiveProfile")
    models = invoke("modelNames")
    decks = invoke("deckNamesAndIds")
    base = anki.model_schema(NORMAL_MODEL)
    if anki.last_error or not base or len(base.get("templates", {})) != 2:
        raise ValueError("The base vocabulary model must have its two normal card directions")
    definition = model_definition(base)
    expected_templates = {
        t["Name"]: {k: v for k, v in t.items() if k != "Name"} for t in definition["cardTemplates"]
    }
    existing = {}
    if MODEL in models:
        existing = anki.model_schema(MODEL)
        if (
            existing["fields"] != definition["inOrderFields"]
            or existing["templates"] != expected_templates
        ):
            raise ValueError(
                "The existing verb model differs; inspect it before changing its templates"
            )
    update_styling = MODEL in models and VERB_FORMS_HINT_CSS.strip() not in existing.get(
        "styling", {}
    ).get("css", "")
    if invoke("getActiveProfile") != profile:
        raise ValueError("Anki profile changed during setup")
    result = {
        "profile": profile,
        "model": MODEL,
        "deck": DECK,
        "createModel": MODEL not in models,
        "createDeck": DECK not in decks,
        "updateStyling": update_styling,
        "applied": apply,
    }
    if apply:
        if MODEL not in models:
            invoke("createModel", **definition)
        elif update_styling:
            invoke(
                "updateModelStyling",
                model={
                    "name": MODEL,
                    "css": existing.get("styling", {}).get("css", "") + "\n" + VERB_FORMS_HINT_CSS,
                },
            )
        if invoke("getActiveProfile") != profile:
            raise ValueError("Anki profile changed during model creation")
        if DECK not in decks:
            invoke("createDeck", deck=DECK)
        current_profile, current_decks = routing.catalog(anki)
        if current_profile != profile:
            raise ValueError("Anki profile changed during setup")
        _, config = routing.load(profile, current_decks)
        # A route initialized while the new deck was absent needs this deliberate binding.
        ref = config["global"][MODEL]
        if ref["deckId"] is None and ref["deckName"] == DECK:
            with closing(sqlite3.connect(routing.path)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                config = json.loads(
                    db.execute(
                        "SELECT config_json FROM deck_routing WHERE profile=?", (profile,)
                    ).fetchone()[0]
                )
                ref = config["global"][MODEL]
                if ref["deckId"] is None and ref["deckName"] == DECK:
                    config["global"][MODEL] = {"deckId": current_decks[DECK], "deckName": DECK}
                    db.execute(
                        "UPDATE deck_routing SET revision=revision+1,config_json=? WHERE profile=?",
                        (json.dumps(config), profile),
                    )
        verified = anki.model_schema(MODEL)
        if (
            anki.last_error
            or not verified
            or verified["fields"] != definition["inOrderFields"]
            or verified["templates"] != expected_templates
            or VERB_FORMS_HINT_CSS.strip() not in verified.get("styling", {}).get("css", "")
        ):
            raise ValueError("Created verb model did not verify")
        result["routing"] = routing.resolve(anki, None, MODEL)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Create the approved model/deck and bind its default route",
    )
    args = parser.parse_args()
    load_environment()
    print(
        json.dumps(
            setup(AnkiConnect(), DeckRouting(), apply=args.apply), indent=2, ensure_ascii=False
        )
    )


if __name__ == "__main__":
    main()
