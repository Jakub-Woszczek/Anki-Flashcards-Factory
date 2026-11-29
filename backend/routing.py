"""Persistent, profile-scoped note-type destinations; Anki owns deck identities."""

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from backend.settings import database_path
from backend.verb_forms import DECK as VERB_DECK
from backend.verb_forms import MODEL as VERB_MODEL

NORMAL_MODEL = "Basic [reverse+audio]"
CUSTOM_MODEL = "Basic dikiMiss [+image]"
DEFAULT_DESTINATIONS = {
    NORMAL_MODEL: "English::8#",
    "Basic [reverse+audio+image]": "English::6#-wiht-picture",
    "TEMP Image recall": "English::5#-image-recall",
    CUSTOM_MODEL: "English::Diki_missing",
    VERB_MODEL: VERB_DECK,
}
NORMAL_MAPPING = {
    "englishField": "en_word",
    "translationField": "pl_translation",
    "audioField": "audio_en",
}


class RoutingError(ValueError):
    pass


class DeckRouting:
    def __init__(self, path: Path | None = None):
        self.path = path or database_path()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS deck_routing (
                profile TEXT PRIMARY KEY, revision INTEGER NOT NULL,
                config_json TEXT NOT NULL)""")

    @staticmethod
    def catalog(anki):
        profile = anki.invoke("getActiveProfile")
        if anki.last_error or not isinstance(profile, str) or not profile:
            raise RoutingError(anki.last_error or "Anki did not identify the active profile")
        decks = anki.invoke("deckNamesAndIds")
        if (
            anki.last_error
            or not isinstance(decks, dict)
            or any(
                not isinstance(name, str) or not name or type(id_) is not int or id_ <= 0
                for name, id_ in decks.items()
            )
            or len(set(decks.values())) != len(decks)
        ):
            raise RoutingError(anki.last_error or "Anki returned an invalid deck inventory")
        if anki.invoke("getActiveProfile") != profile or anki.last_error:
            raise RoutingError("Anki profile changed while reading destinations; refresh routing")
        return profile, decks

    def load(self, profile, decks):
        initial = {
            "global": {
                model: {"deckId": decks.get(name), "deckName": name}
                for model, name in DEFAULT_DESTINATIONS.items()
            },
            "sources": {},
        }
        with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            db.execute(
                "INSERT OR IGNORE INTO deck_routing VALUES (?,1,?)",
                (profile, json.dumps(initial)),
            )
            row = db.execute(
                "SELECT revision,config_json FROM deck_routing WHERE profile=?", (profile,)
            ).fetchone()
            revision, config = row[0], json.loads(row[1])
            missing = set(DEFAULT_DESTINATIONS) - set(config["global"])
            if missing:
                for model in missing:
                    config["global"][model] = initial["global"][model]
                revision += 1
                db.execute(
                    "UPDATE deck_routing SET revision=?,config_json=? WHERE profile=?",
                    (
                        revision,
                        json.dumps(config),
                        profile,
                    ),
                )
        return revision, config

    @staticmethod
    def describe(ref, decks):
        name = next((name for name, id_ in decks.items() if id_ == ref["deckId"]), None)
        return {**ref, "deckName": name or ref["deckName"], "missing": name is None}

    def settings(self, anki, sources):
        profile, decks = self.catalog(anki)
        revision, config = self.load(profile, decks)
        return {
            "profile": profile,
            "revision": revision,
            "models": list(DEFAULT_DESTINATIONS),
            "decks": [{"id": id_, "name": name} for name, id_ in sorted(decks.items())],
            "sourceFiles": sources,
            "global": {m: self.describe(ref, decks) for m, ref in config["global"].items()},
            "sources": {
                source: {m: self.describe(ref, decks) for m, ref in rules.items()}
                for source, rules in config["sources"].items()
            },
        }

    def save(self, anki, sources, profile, revision, global_rules, source_rules):
        current_profile, decks = self.catalog(anki)
        if profile != current_profile:
            raise RoutingError("Anki profile changed; reopen Default routing")
        self.load(profile, decks)
        by_id = {id_: name for name, id_ in decks.items()}

        def reference(id_):
            if type(id_) is not int or id_ not in by_id:
                raise RoutingError("Choose an existing Anki deck for each routing rule")
            return {"deckId": id_, "deckName": by_id[id_]}

        if set(global_rules) != set(DEFAULT_DESTINATIONS):
            raise RoutingError("Configure all global note-type destinations")
        if set(source_rules) - set(sources):
            raise RoutingError("A routing source is no longer available; refresh source files")
        config: dict[str, Any] = {
            "global": {m: reference(id_) for m, id_ in global_rules.items()},
            "sources": {},
        }
        for source, rules in source_rules.items():
            if set(rules) - set(DEFAULT_DESTINATIONS):
                raise RoutingError("Unsupported note type in source routing")
            configured = {m: reference(id_) for m, id_ in rules.items() if id_ is not None}
            if configured:
                config["sources"][source] = configured
        with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            updated = db.execute(
                "UPDATE deck_routing SET revision=revision+1,config_json=? "
                "WHERE profile=? AND revision=?",
                (json.dumps(config), profile, revision),
            ).rowcount
            if not updated:
                raise RoutingError("Routing changed in another window; refresh before saving")
        return self.settings(anki, sources)

    def resolve(self, anki, source, model, override=None):
        profile, decks = self.catalog(anki)
        _, config = self.load(profile, decks)
        override = override or {}
        if not isinstance(override, dict):
            raise RoutingError("The one-card destination must be an object")
        if override.get("deckName") is not None and not isinstance(override["deckName"], str):
            raise RoutingError("The one-card deck name must be text")
        if override.get("deckId") is not None and (
            type(override["deckId"]) is not int or override["deckId"] <= 0
        ):
            raise RoutingError("The one-card deck identity must be a positive integer")
        if override.get("deckId") is not None or override.get("deckName"):
            if (override.get("deckId") is not None and override.get("profile") != profile) or (
                override.get("profile") and override["profile"] != profile
            ):
                raise RoutingError("The one-card override belongs to another Anki profile")
            id_ = override.get("deckId")
            if id_ is None:
                # Existing drafts used names. Accept only a currently existing deck.
                id_ = decks.get(override.get("deckName"))
            ref = {"deckId": id_, "deckName": override.get("deckName") or "selected deck"}
            origin = "one-card override"
        elif model in config["sources"].get(source, {}):
            ref = config["sources"][source][model]
            origin = "source rule"
        elif model in config["global"]:
            ref = config["global"][model]
            origin = "global default"
        else:
            raise RoutingError(f"No default destination for {model}; choose a one-card override")
        described = self.describe(ref, decks)
        if described["missing"]:
            raise RoutingError(
                f"Destination {described['deckName']} is missing; choose an existing deck in "
                "Default routing or use a one-card override"
            )
        result = {
            "deckId": described["deckId"],
            "deckName": described["deckName"],
            "profile": profile,
            "modelName": model,
            "routingOrigin": origin,
        }
        result["routingToken"] = hashlib.sha256(
            json.dumps(result, sort_keys=True).encode()
        ).hexdigest()
        return result

    @staticmethod
    def check_token(target, token):
        if token is not None and token != target["routingToken"]:
            raise RoutingError(
                "Destination changed since preview; refresh the preview before saving"
            )

    @classmethod
    def validate_target(cls, anki, target):
        """Recheck immediately before submission; never create a missing deck."""
        if "deckId" not in target:
            return
        profile, decks = cls.catalog(anki)
        if profile != target["profile"] or decks.get(target["deckName"]) != target["deckId"]:
            raise RoutingError("Anki destination changed before saving; refresh the preview")
