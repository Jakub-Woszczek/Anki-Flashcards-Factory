import importlib
import json
import tempfile
from pathlib import Path
from typing import Any
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from backend.routing import (
    CUSTOM_MODEL,
    DEFAULT_DESTINATIONS,
    NORMAL_MAPPING,
    NORMAL_MODEL,
    DeckRouting,
    RoutingError,
)
from backend.services import FactoryService, ServiceError
from backend.storage import SessionStore
from backend.word_completion import WordCompletion
from external_apis.diki_resources import NoAudio
from tests.test_word_completion import MemoryAnki

IMAGE_MODEL = "Basic [reverse+audio+image]"


class RoutingAnki(MemoryAnki):
    def __init__(self):
        super().__init__()
        self.deck_ids = {name: i for i, name in enumerate(DEFAULT_DESTINATIONS.values(), 10)}
        self.deck_ids["English::9#-books-fablehaven"] = 20
        self.deck_ids["English::Other"] = 21
        self.deck_ids["English::Old"] = 22
        self.deck_ids["English::Reverse"] = 23
        self.mutate_profile = False

    def invoke(self, action, **params) -> Any:
        if action == "deckNamesAndIds":
            if self.mutate_profile:
                self.profile = "Changed profile"
            return dict(self.deck_ids)
        return super().invoke(action, **params)

    def model_schema(self, model):
        return {
            "name": model,
            "fields": ["en_word", "pl_translation", "audio_en", "image", "sentences"],
        }


class RoutingTests(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / "words_to_add.txt").write_text("take\nnext\n")
        (self.root / "Fablehaven.txt").write_text("take\nnext\n")
        self.service: Any = FactoryService.__new__(FactoryService)
        self.service.sessions = SessionStore(self.root / "test.sqlite3", self.root)
        self.service.completions = WordCompletion(
            self.service.sessions.path, self.root / "words_to_add.txt"
        )
        self.routing = self.service.routing = DeckRouting(self.service.sessions.path)
        self.anki = self.service.anki = RoutingAnki()
        self.service.notes = Mock()
        self.service.notes.get_note_id.return_value = None
        self.service.diki = Mock(last_error="No audio")
        self.service.diki.fetch_audio.side_effect = NoAudio("No audio")
        self.sources = [s["source"] for s in self.service.list_sessions()]
        self.main = next(
            s for s in self.service.list_sessions() if s["source"] == "words_to_add.txt"
        )
        self.book = next(s for s in self.service.list_sessions() if s["source"] == "Fablehaven.txt")

    def configure(self, source_rules=None, global_changes=None):
        settings = self.routing.settings(self.anki, self.sources)
        global_rules = {m: r["deckId"] for m, r in settings["global"].items()}
        global_rules.update(global_changes or {})
        return self.routing.save(
            self.anki,
            self.sources,
            settings["profile"],
            settings["revision"],
            global_rules,
            source_rules or {},
        )

    def draft(self, source=None, **extra):
        session = self.service.sessions.get_session((source or self.main)["id"])
        self.service.sessions.update_session(
            session["id"],
            deck_name="English::D1",
            model_name=NORMAL_MODEL,
            field_mapping=dict(NORMAL_MAPPING),
        )
        self.service.sessions.replace_current_draft(
            session["id"],
            {
                "entryId": session["current"]["id"],
                "word": "take",
                "resolvedWord": "take",
                "groups": [[{"value": "brać", "selected": True}]],
                "tags": [],
                **extra,
            },
        )
        return self.service.sessions.get_session(session["id"])

    def test_defaults_persist_by_id_and_rename_does_not_require_reconfiguration(self):
        before = self.routing.resolve(self.anki, "words_to_add.txt", NORMAL_MODEL)
        id_ = self.anki.deck_ids.pop("English::8#")
        self.anki.deck_ids["English::8#-renamed"] = id_
        restarted = DeckRouting(self.service.sessions.path)
        after = restarted.resolve(self.anki, "words_to_add.txt", NORMAL_MODEL)
        self.assertEqual(after["deckId"], before["deckId"])
        self.assertEqual(after["deckName"], "English::8#-renamed")
        self.assertNotEqual(after["routingToken"], before["routingToken"])

    def test_deleted_deck_is_not_rebound_to_another_deck_with_same_name(self):
        self.routing.settings(self.anki, self.sources)
        self.anki.deck_ids["English::8#"] = 100
        with self.assertRaisesRegex(RoutingError, "missing"):
            self.routing.resolve(self.anki, "words_to_add.txt", NORMAL_MODEL)
        self.assertTrue(
            self.routing.settings(self.anki, self.sources)["global"][NORMAL_MODEL]["missing"]
        )
        self.assertEqual(self.anki.add_calls, 0)

    def test_missing_seed_requires_explicit_configuration_even_if_deck_appears_later(self):
        del self.anki.deck_ids["English::8#"]
        self.routing.settings(self.anki, self.sources)
        self.anki.deck_ids["English::8#"] = 100
        with self.assertRaises(RoutingError):
            self.routing.resolve(self.anki, None, NORMAL_MODEL)
        self.configure(global_changes={NORMAL_MODEL: 100})
        self.assertEqual(self.routing.resolve(self.anki, None, NORMAL_MODEL)["deckId"], 100)

    def test_source_rule_only_overrides_its_model_and_can_return_to_inheritance(self):
        self.configure({"Fablehaven.txt": {NORMAL_MODEL: 20}})
        book = self.routing.resolve(self.anki, "Fablehaven.txt", NORMAL_MODEL)
        picture = self.routing.resolve(self.anki, "Fablehaven.txt", IMAGE_MODEL)
        main = self.routing.resolve(self.anki, "words_to_add.txt", NORMAL_MODEL)
        self.assertEqual((book["deckId"], book["routingOrigin"]), (20, "source rule"))
        self.assertEqual(picture["deckName"], "English::6#-wiht-picture")
        self.assertEqual(main["deckName"], "English::8#")
        self.configure({"Fablehaven.txt": {NORMAL_MODEL: None}})
        self.assertEqual(
            self.routing.resolve(self.anki, "Fablehaven.txt", NORMAL_MODEL)["deckId"],
            main["deckId"],
        )

    def test_picture_selection_and_removal_resolve_effective_model_before_deck(self):
        self.configure({"Fablehaven.txt": {NORMAL_MODEL: 20}})
        session = self.draft(self.book)
        normal = self.service._creation_target(session, session["draft"])
        image = {**session["draft"], "selectedImage": {"id": "prepared-picture"}}
        picture = self.service._creation_target(session, image)
        restored = self.service._creation_target(session, session["draft"])
        self.assertEqual(normal["deckId"], 20)
        self.assertEqual(picture["modelName"], IMAGE_MODEL)
        self.assertEqual(picture["deckName"], "English::6#-wiht-picture")
        self.assertEqual(restored, normal)
        image["targetOverride"] = {"deckId": 21, "profile": self.anki.profile}
        self.assertEqual(self.service._creation_target(session, image)["deckId"], 21)
        self.assertEqual(self.service._creation_target(session, image)["modelName"], IMAGE_MODEL)

    def test_creation_ignores_obsolete_queue_target_and_preserves_unfinished_draft(self):
        session = self.draft()
        loaded = self.service.session(session["id"])
        self.assertIsNone(loaded["deckName"])
        self.assertEqual(loaded["draft"], session["draft"])
        preview = self.service.preview_current(session["id"])
        self.assertEqual(preview["target"]["deckName"], "English::8#")
        self.service.commit_current(
            session["id"], "create", [], None, routing_token=preview["target"]["routingToken"]
        )
        self.assertEqual(self.anki.decks[123], "English::8#")
        self.assertEqual((self.root / "words_to_add.txt").read_text(), "next\n")

    def test_stale_preview_is_rejected_before_any_note_or_media_write(self):
        session = self.draft()
        preview = self.service.preview_current(session["id"])
        self.configure(global_changes={NORMAL_MODEL: 21})
        with self.assertRaisesRegex(RoutingError, "changed since preview"):
            self.service.commit_current(
                session["id"], "create", [], None, routing_token=preview["target"]["routingToken"]
            )
        self.assertEqual(self.anki.add_calls, 0)
        self.assertEqual((self.root / "words_to_add.txt").read_text(), "take\nnext\n")

    def test_destination_deleted_during_audio_preparation_never_recreates_deck(self):
        session = self.draft()

        def audio(_word):
            del self.anki.deck_ids["English::8#"]
            return False

        self.service._write_audio = audio
        with self.assertRaisesRegex(RoutingError, "destination changed"):
            self.service.commit_current(session["id"], "create", [], None)
        self.assertEqual(self.anki.add_calls, 0)

    def test_pre_submission_destination_failure_can_be_corrected_without_recovery(self):
        session = self.draft()

        def audio(_word):
            self.anki.deck_ids.pop("English::8#", None)
            return False

        self.service._write_audio = audio
        with self.assertRaises(RoutingError):
            self.service.commit_current(session["id"], "create", [], None)
        self.configure(global_changes={NORMAL_MODEL: 21})
        self.service.commit_current(session["id"], "create", [], None)
        self.assertEqual(self.anki.add_calls, 1)
        self.assertEqual(self.anki.decks[123], "English::Other")

    def test_custom_defaults_and_explicit_custom_destination(self):
        session = self.draft()
        self.service.create_custom_card(session["id"], None, CUSTOM_MODEL, {"en_word": "take"})
        self.assertEqual(self.anki.decks[123], "English::Diki_missing")
        self.assertEqual(self.anki.notes[123]["modelName"], CUSTOM_MODEL)
        book = self.draft(self.book)
        self.service.create_custom_card(
            book["id"], "English::Other", CUSTOM_MODEL, {"en_word": "take"}
        )
        self.assertEqual(self.anki.decks[123], "English::Other")

    def test_update_override_routes_split_cards_when_global_destination_is_missing(self):
        session = self.draft()
        self.anki.add_note(
            "English::Old", NORMAL_MODEL, {"en_word": "take", "pl_translation": "old"}
        )
        self.anki.cards[123] = [
            {"cardId": 1, "deckName": "English::Old"},
            {"cardId": 2, "deckName": "English::Reverse"},
        ]
        self.service.sessions.replace_current_draft(
            session["id"],
            {
                **session["draft"],
                "existingNoteId": 123,
                "targetOverride": {"deckName": "English::Other"},
            },
        )
        del self.anki.deck_ids["English::8#"]
        self.service.commit_current(session["id"], "update", [], None)
        self.assertEqual(
            [card["deckName"] for card in self.anki.cards[123]],
            ["English::Other", "English::Other"],
        )
        self.assertEqual(self.anki.notes[123]["fields"]["pl_translation"]["value"], "brać")

    def test_interrupted_creation_reuses_original_destination_after_rules_change(self):
        session = self.draft()
        self.anki.timeout_after_add = True
        with self.assertRaises(ServiceError):
            self.service.commit_current(session["id"], "create", [], None)
        self.assertEqual(self.anki.add_calls, 1)
        self.configure(global_changes={NORMAL_MODEL: 21})
        self.anki.timeout_after_add = False
        self.service.commit_current(session["id"], "create", [], None)
        self.assertEqual(self.anki.add_calls, 1)
        self.assertEqual(self.anki.decks[123], "English::8#")

    def test_changed_content_after_uncertain_save_cannot_create_a_second_note(self):
        session = self.draft()
        self.anki.timeout_after_add = True
        with self.assertRaises(ServiceError):
            self.service.commit_current(session["id"], "create", [], None)
        self.service.sessions.replace_current_draft(
            session["id"],
            {
                **session["draft"],
                "groups": [[{"value": "different", "selected": True}]],
            },
        )
        with self.assertRaisesRegex(ServiceError, "earlier save"):
            self.service.commit_current(session["id"], "create", [], None)
        self.assertEqual(self.anki.add_calls, 1)

    def test_uncertain_custom_save_cannot_be_replaced_by_ordinary_creation(self):
        session = self.draft()
        self.anki.timeout_after_add = True
        with self.assertRaises(ServiceError):
            self.service.create_custom_card(session["id"], None, CUSTOM_MODEL, {"en_word": "take"})
        with self.assertRaisesRegex(ServiceError, "earlier custom save"):
            self.service.commit_current(session["id"], "create", [], None)
        self.assertEqual(self.anki.add_calls, 1)

    def test_unknown_types_require_explicit_existing_deck_and_ids_require_profile(self):
        with self.assertRaisesRegex(RoutingError, "No default destination"):
            self.routing.resolve(self.anki, None, "Another model")
        override = {"deckId": 21, "profile": self.anki.profile}
        self.assertEqual(
            self.routing.resolve(self.anki, None, "Another model", override)["deckId"], 21
        )
        for bad in [{"deckId": True}, {"deckId": 21}, {"deckName": ["not text"]}]:
            with self.subTest(override=bad), self.assertRaises(RoutingError):
                self.routing.resolve(self.anki, None, NORMAL_MODEL, bad)

    def test_deck_catalog_rejects_partial_reads_and_profile_change(self):
        original = self.anki.invoke
        self.anki.invoke = Mock(
            side_effect=lambda action, **params: (
                {"one": True} if action == "deckNamesAndIds" else original(action, **params)
            )
        )
        with self.assertRaisesRegex(RoutingError, "invalid deck inventory"):
            self.routing.settings(self.anki, self.sources)
        self.anki.invoke = original
        self.anki.mutate_profile = True
        with self.assertRaisesRegex(RoutingError, "profile changed"):
            self.routing.settings(self.anki, self.sources)

    def test_uncertain_creation_can_be_verified_after_destination_rename(self):
        session = self.draft()
        self.anki.timeout_after_add = True
        with self.assertRaises(ServiceError):
            self.service.commit_current(session["id"], "create", [], None)
        self.anki.deck_ids["English::Renamed"] = self.anki.deck_ids.pop("English::8#")
        self.anki.decks[123] = "English::Renamed"
        self.service.routing = DeckRouting(self.service.sessions.path)
        self.service.completions = WordCompletion(
            self.service.sessions.path, self.root / "words_to_add.txt"
        )
        self.service.commit_current(session["id"], "create", [], None)
        self.assertEqual(self.anki.add_calls, 1)
        self.assertEqual((self.root / "words_to_add.txt").read_text(), "next\n")

    def test_interrupted_custom_save_retains_original_route(self):
        session = self.draft()
        self.anki.timeout_after_add = True
        with self.assertRaises(ServiceError):
            self.service.create_custom_card(session["id"], None, CUSTOM_MODEL, {"en_word": "take"})
        self.configure(global_changes={CUSTOM_MODEL: 21})
        self.anki.timeout_after_add = False
        self.service.create_custom_card(session["id"], None, CUSTOM_MODEL, {"en_word": "take"})
        self.assertEqual(self.anki.add_calls, 1)
        self.assertEqual(self.anki.decks[123], "English::Diki_missing")

    def test_profile_identity_is_part_of_overrides_and_preview_tokens(self):
        old = self.routing.resolve(self.anki, None, NORMAL_MODEL)
        self.anki.profile = "Second profile"
        fresh = self.routing.resolve(self.anki, None, NORMAL_MODEL)
        with self.assertRaisesRegex(RoutingError, "changed since preview"):
            DeckRouting.check_token(fresh, old["routingToken"])
        with self.assertRaisesRegex(RoutingError, "another Anki profile"):
            self.routing.resolve(
                self.anki, None, NORMAL_MODEL, {"deckId": old["deckId"], "profile": old["profile"]}
            )
        self.anki.mutate_profile = True
        with self.assertRaisesRegex(RoutingError, "profile changed"):
            self.routing.resolve(self.anki, None, NORMAL_MODEL)

    def test_settings_api_rejects_stale_revision_invalid_sources_and_deleted_ids(self):
        with patch("backend.services.FactoryService", return_value=self.service):
            routes = importlib.import_module("backend.app")
        with patch.object(routes, "service", self.service):
            client = TestClient(routes.app)
            self.addCleanup(client.close)
            settings = client.get("/backend/routing").json()
            body = {
                "profile": settings["profile"],
                "revision": settings["revision"],
                "globalRules": {m: r["deckId"] for m, r in settings["global"].items()},
                "sourceRules": {"Fablehaven.txt": {NORMAL_MODEL: 20}},
            }
            self.assertEqual(client.put("/backend/routing", json=body).status_code, 200)
            self.assertEqual(client.put("/backend/routing", json=body).status_code, 409)
            body["revision"] += 1
            body["sourceRules"] = {"../outside.txt": {NORMAL_MODEL: 20}}
            self.assertEqual(client.put("/backend/routing", json=body).status_code, 409)
            body["sourceRules"] = {}
            body["globalRules"][NORMAL_MODEL] = 999
            self.assertEqual(client.put("/backend/routing", json=body).status_code, 409)
            resolved = client.post(
                "/backend/routing/resolve",
                json={"source": "Fablehaven.txt", "modelName": NORMAL_MODEL},
            )
            self.assertEqual(resolved.json()["deckId"], 20)
        self.assertEqual(self.anki.add_calls, 0)

    def test_read_only_audit_history_is_preserved_when_routing_changes(self):
        self.configure()
        with self.service.completions.connect() as db:
            db.execute(
                "INSERT INTO word_saves (id,profile,word,intent,reason,expected_json,state,created_at) VALUES (?,?,?,?,?,?,?,?)",
                (
                    "historical",
                    "Test profile",
                    "old",
                    "digest",
                    "create",
                    json.dumps({"deckName": "English::D1"}),
                    "verified",
                    "then",
                ),
            )
        self.configure(global_changes={NORMAL_MODEL: 21})
        self.assertEqual(
            json.loads(self.service.completions.get("historical")["expected_json"])["deckName"],
            "English::D1",
        )
