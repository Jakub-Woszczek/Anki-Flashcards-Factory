import copy
import tempfile
import threading
from pathlib import Path
from typing import Any
from unittest import TestCase
from unittest.mock import Mock, patch

from backend.services import FactoryService, ServiceError
from backend.storage import SessionStore
from backend.word_completion import VerificationError, WordCompletion
from backend.word_list import append_word, atomic_write
from external_apis.diki_resources import NoAudio
from tests.completion_helpers import IsolatedRouting
from tools.clean_words_to_add import clean


class MemoryAnki:
    last_error = None

    def __init__(self):
        self.notes = {}
        self.decks = {}
        self.cards = {}
        self.add_calls = 0
        self.profile = "Test profile"
        self.bad_read = False
        self.timeout_after_add = False
        self.reply = 123

    def invoke(self, action, **_params):
        self.last_error = None
        if action == "getActiveProfile":
            return self.profile
        if action == "findNotes":
            return list(self.notes)
        raise AssertionError(action)

    def add_note(self, deck, model, fields, tags=None):
        self.add_calls += 1
        self.notes[123] = {
            "noteId": 123,
            "modelName": model,
            "fields": {name: {"value": value} for name, value in fields.items()},
            "tags": list(tags or []),
        }
        self.decks[123] = deck
        if self.timeout_after_add:
            self.last_error = "Timed out after Anki accepted the note"
            return None
        return self.reply

    def get_note(self, note_id):
        self.last_error = None
        if self.bad_read:
            self.last_error = "Read-back unavailable"
            return None
        return copy.deepcopy(self.notes.get(note_id))

    def notes_info(self, ids):
        self.last_error = None
        return [copy.deepcopy(self.notes[note_id]) for note_id in ids]

    def find_notes_by_field(self, field, value):
        self.last_error = None
        return [
            note_id
            for note_id, note in self.notes.items()
            if note["fields"].get(field, {}).get("value") == value
        ]

    def get_note_cards(self, note_id):
        self.last_error = None
        return copy.deepcopy(
            self.cards.get(note_id, [{"cardId": note_id * 10, "deckName": self.decks[note_id]}])
        )

    def update_note_fields(self, note_id, fields):
        self.notes[note_id]["fields"].update(
            {name: {"value": value} for name, value in fields.items()}
        )

    def change_deck(self, card_ids, deck_name):
        self.last_error = None
        for _note_id, cards in self.cards.items():
            if any(card["cardId"] in card_ids for card in cards):
                for card in cards:
                    if card["cardId"] in card_ids:
                        card["deckName"] = deck_name
        for note_id, _note in self.notes.items():
            if note_id * 10 in card_ids:
                self.decks[note_id] = deck_name

    def add_tag_to_note(self, note_id, tag):
        self.notes[note_id]["tags"].append(tag)

    def remove_tag_from_note(self, note_id, tag):
        self.notes[note_id]["tags"].remove(tag)

    def model_schema(self, model):
        return {"name": model, "fields": ["en_word", "pl_translation", "audio_en"]}

    def sync(self):
        return True


class TestWordCompletion(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.words = self.root / "words.txt"
        self.original = b"Take\r\n\r\nkeep  this\r\n take \r\nlast"
        self.words.write_bytes(self.original)
        self.store = WordCompletion(self.root / "test.sqlite3", self.words)
        self.anki = MemoryAnki()
        self.service: Any = FactoryService.__new__(FactoryService)
        self.service.completions = self.store
        self.service.routing = IsolatedRouting()
        self.service.anki = self.anki
        self.service.notes = Mock()
        self.service.notes.get_note_id.return_value = None
        self.service.diki = Mock(last_error="Audio unavailable")
        self.service.diki.fetch_audio.side_effect = NoAudio("Audio unavailable")
        self.target = {
            "deckName": "English",
            "modelName": "Basic",
            "fieldMapping": {
                "englishField": "en_word",
                "translationField": "pl_translation",
                "audioField": "audio_en",
            },
        }

    def commit(self, action="create", note_id=None):
        # These legacy bulk-cleanup checks deliberately invoke cleanup explicitly.
        # Interactive source completion is covered separately below.
        result = self.service._perform_commit(
            self.target,
            {"en_word": "take", "pl_translation": "brać", "audio_en": "[sound:take.mp3]"},
            ["test"],
            [],
            action,
            note_id,
            "take",
            None,
            None,
        )
        try:
            result.update(self.store.cleanup([result["saveId"]]))
        except OSError as error:
            result.update(cleanupPending=True, cleanupWarning=str(error))
        return result

    def source_session(self):
        self.service.sessions = SessionStore(self.store.db_path, self.root)
        session_id = next(
            source["id"]
            for source in self.service.sessions.list_sessions()
            if source["source"] == "words.txt"
        )
        session = self.service.sessions.update_session(
            session_id,
            deck_name=self.target["deckName"],
            model_name=self.target["modelName"],
            field_mapping=self.target["fieldMapping"],
        )
        return self.service.sessions.replace_current_draft(
            session_id,
            {
                "entryId": session["current"]["id"],
                "word": "take",
                "groups": [[{"value": "brać", "selected": True}]],
                "tags": [],
            },
        )

    def test_read_back_archives_exact_lines_and_preserves_remaining_bytes(self):
        result = self.commit()
        self.assertTrue(result["verified"])
        self.assertEqual(result["removedLines"], 2)
        self.assertEqual(self.words.read_bytes(), b"\r\nkeep  this\r\nlast")
        self.assertEqual(Path(result["backupPath"]).read_bytes(), self.original)
        with self.store.connect() as db:
            archived = db.execute(
                "SELECT original_line FROM word_list_archive ORDER BY line_number"
            ).fetchall()
            self.assertEqual([row[0] for row in archived], [b"Take\r\n", b" take \r\n"])
            self.assertEqual(
                tuple(db.execute("SELECT en_word,note_id FROM note_index").fetchone()),
                ("take", 123),
            )
            self.assertEqual(db.execute("SELECT state FROM word_saves").fetchone()[0], "cleaned")

    def test_acknowledged_unverified_creation_does_not_authorize_legacy_bulk_cleanup(self):
        session = self.source_session()
        self.anki.bad_read = True
        result = self.service.commit_current(session["id"], "create", [], None)
        self.assertFalse(result["verified"])
        self.assertIn("Read-back unavailable", result["confirmationWarning"])
        with self.assertRaisesRegex(VerificationError, "Unverified words"):
            self.store.cleanup([result["saveId"]])
        self.assertEqual(self.words.read_bytes(), b"\r\nkeep  this\r\n take \r\nlast")
        self.assertEqual(self.anki.add_calls, 1)

    def test_add_timeout_resolves_saved_payload_without_creating_duplicate(self):
        self.anki.timeout_after_add = True
        with self.assertRaises(ServiceError):
            self.commit()
        self.assertEqual(self.words.read_bytes(), self.original)
        self.assertTrue(self.commit()["verified"])
        self.assertEqual(self.anki.add_calls, 1)

    def test_unknown_save_without_matching_note_never_blindly_retries_add(self):
        self.anki.timeout_after_add = True
        with self.assertRaises(ServiceError):
            self.commit()
        self.anki.notes.clear()
        with self.assertRaisesRegex(ServiceError, "could not be resolved uniquely"):
            self.commit()
        self.assertEqual(self.anki.add_calls, 1)
        self.assertEqual(self.words.read_bytes(), self.original)

    def test_non_integer_id_is_not_success(self):
        self.anki.reply = True
        with self.assertRaises(ServiceError):
            self.commit()
        self.assertEqual(self.words.read_bytes(), self.original)

    def test_every_submitted_field_model_tags_and_deck_are_verified(self):
        self.anki.add_note(
            "English", "Basic", {"en_word": "take", "pl_translation": "brać"}, ["test"]
        )
        expected = {
            "deckName": "English",
            "modelName": "Basic",
            "fields": {"en_word": "take", "pl_translation": "brać"},
            "tags": ["test"],
            "removeTags": ["old"],
        }
        cases = [
            lambda: self.anki.notes[123]["fields"]["pl_translation"].update(value="wrong"),
            lambda: self.anki.notes[123].update(modelName="Wrong model"),
            lambda: self.anki.notes[123].update(tags=[]),
            lambda: self.anki.notes[123].update(tags=["test", "old"]),
            lambda: self.anki.decks.update({123: "Other deck"}),
        ]
        for change in cases:
            with self.subTest(change=change):
                self.anki.add_note(
                    "English", "Basic", {"en_word": "take", "pl_translation": "brać"}, ["test"]
                )
                change()
                with self.assertRaises(VerificationError):
                    self.store.compare(self.anki, 123, expected)

    def test_field_mismatch_during_save_keeps_list_and_pending_note_id(self):
        real_get = self.anki.get_note

        def corrupted(note_id):
            note = real_get(note_id)
            assert note is not None
            note["fields"]["pl_translation"]["value"] = "wrong"
            return note

        with patch.object(self.anki, "get_note", side_effect=corrupted):
            with self.assertRaisesRegex(ServiceError, "field pl_translation"):
                self.commit()
        self.assertEqual(self.words.read_bytes(), self.original)
        with self.store.connect() as db:
            row = db.execute("SELECT state,note_id FROM word_saves").fetchone()
            self.assertEqual(tuple(row), ("pending", 123))

    def test_cleanup_failure_is_replayed_after_restart_without_second_add(self):
        def fail_replacement(path, content):
            if path == self.words:
                raise OSError("disk busy")
            atomic_write(path, content)

        with patch("backend.word_completion.atomic_write", side_effect=fail_replacement):
            result = self.commit()
        self.assertTrue(result["cleanupPending"])
        self.assertEqual(self.words.read_bytes(), self.original)
        self.service.completions = WordCompletion(self.store.db_path, self.words)
        result = self.commit()
        self.assertFalse(result["cleanupPending"])
        self.assertEqual(self.anki.add_calls, 1)
        self.assertNotIn(b"take", self.words.read_bytes().lower())

    def test_completed_operation_is_idempotent(self):
        self.commit()
        result = self.commit()
        self.assertTrue(result["resumed"])
        self.assertEqual(self.anki.add_calls, 1)
        self.assertEqual(result["removedLines"], 0)

    def test_readded_word_is_removed_after_fresh_verification_of_previous_save(self):
        self.commit()
        append_word(self.words, "TAKE")
        self.assertEqual(self.commit()["removedLines"], 1)
        self.assertEqual(self.anki.add_calls, 1)
        self.assertNotIn(b"take", self.words.read_bytes().lower())

    def test_update_preserves_existing_audio_and_checks_final_state(self):
        self.anki.add_note(
            "Old deck",
            "Basic",
            {"en_word": "take", "pl_translation": "old", "audio_en": "[sound:old.mp3]"},
            ["old"],
        )
        result = self.commit("update", 123)
        self.assertTrue(result["verified"])
        self.assertEqual(self.anki.notes[123]["fields"]["audio_en"]["value"], "[sound:old.mp3]")
        self.assertNotIn("noAudio", self.anki.notes[123]["tags"])
        self.assertEqual(result["removedLines"], 2)

    def test_update_moves_all_note_cards_to_selected_destination(self):
        self.anki.add_note("Old deck", "Basic", {"en_word": "take", "pl_translation": "old"}, [])
        result = self.commit("update", 123)
        self.assertTrue(result["verified"])
        self.assertEqual(self.anki.decks[123], "English")
        self.assertEqual(self.anki.notes[123]["fields"]["pl_translation"]["value"], "brać")
        self.assertEqual(result["noteId"], 123)

    def test_update_moves_sibling_cards_from_different_decks_together(self):
        self.anki.add_note("Old deck", "Basic", {"en_word": "take", "pl_translation": "old"}, [])
        cards = [
            {"cardId": 1230, "deckName": "Old deck"},
            {"cardId": 1231, "deckName": "Reverse deck"},
        ]
        self.anki.cards[123] = copy.deepcopy(cards)
        result = self.commit("update", 123)
        self.assertTrue(result["verified"])
        self.assertEqual(
            self.anki.get_note_cards(123),
            [
                {"cardId": 1230, "deckName": "English"},
                {"cardId": 1231, "deckName": "English"},
            ],
        )

    def test_update_refuses_note_type_change_without_modifying_note_or_cards(self):
        self.anki.add_note("Old deck", "Basic", {"en_word": "take", "pl_translation": "old"}, [])
        original_fields = copy.deepcopy(self.anki.notes[123]["fields"])
        target = {**self.target, "modelName": "Basic [reverse+audio+image]"}
        with self.assertRaisesRegex(ServiceError, "cannot safely convert"):
            self.service._perform_commit(
                target,
                {"en_word": "take", "pl_translation": "brać"},
                [],
                [],
                "update",
                123,
                "take",
                None,
                None,
            )
        self.assertEqual(self.anki.notes[123]["fields"], original_fields)
        self.assertEqual(self.anki.decks[123], "Old deck")
        self.assertEqual(self.words.read_bytes(), self.original)

    def test_update_retry_reapplies_destination_and_fields_before_cleanup(self):
        self.anki.add_note("Old deck", "Basic", {"en_word": "take", "pl_translation": "old"}, [])
        real_update = self.anki.update_note_fields
        first_write = True

        def update_and_move(note_id, fields):
            nonlocal first_write
            real_update(note_id, fields)
            if first_write:
                self.anki.decks[note_id] = "Unexpected deck"
                first_write = False

        with patch.object(self.anki, "update_note_fields", side_effect=update_and_move) as update:
            with self.assertRaisesRegex(ServiceError, "card/deck"):
                self.commit("update", 123)
            self.assertEqual(self.words.read_bytes(), self.original)
            self.service.completions = WordCompletion(self.store.db_path, self.words)
            result = self.commit("update", 123)
            self.assertEqual(update.call_count, 1)
        self.assertTrue(result["resumed"])
        self.assertTrue(result["verified"])
        self.assertEqual(self.anki.decks[123], "English")

    def test_update_requires_readable_original_card_decks(self):
        self.anki.add_note("Old deck", "Basic", {"en_word": "take", "pl_translation": "old"}, [])
        with patch.object(self.anki, "get_note_cards", return_value=[]):
            with self.assertRaisesRegex(ServiceError, "cards"):
                self.commit("update", 123)
        self.assertEqual(self.anki.notes[123]["fields"]["pl_translation"]["value"], "old")
        self.assertEqual(self.words.read_bytes(), self.original)

    def test_review_update_moves_all_cards_to_routed_destination(self):
        self.anki.add_note("Old deck", "Basic", {"en_word": "take", "pl_translation": "old"}, [])
        result = self.service.review_item_commit(
            note_id=123,
            card_id=None,
            draft={"word": "take", "groups": [[{"value": "brać", "selected": True}]], "tags": []},
            action="update",
            remove_tags=[],
            flag=None,
            deck_name=self.target["deckName"],
            model_name=self.target["modelName"],
            field_mapping=self.target["fieldMapping"],
        )
        self.assertTrue(result["verified"])
        self.assertEqual(self.anki.decks[123], "English")
        self.assertEqual(self.words.read_bytes(), self.original)

    def test_discard_consumes_one_entry_without_calling_anki(self):
        session = self.source_session()
        with patch.object(
            self.anki, "invoke", side_effect=AssertionError("Anki must not be contacted")
        ):
            self.service.discard_current(session["id"], entry_id=session["current"]["id"])
        self.assertEqual(self.words.read_bytes(), b"\r\nkeep  this\r\n take \r\nlast")

    def test_custom_card_is_read_back_before_removing_word(self):
        session = self.source_session()
        result = self.service.create_custom_card(
            session["id"], "English", "Basic", {"en_word": "take"}
        )
        self.assertTrue(result["verified"])
        self.assertEqual(result["removedLines"], 1)
        self.assertEqual(self.words.read_bytes(), b"\r\nkeep  this\r\n take \r\nlast")

    def test_failed_custom_verification_does_not_advance_queue(self):
        session = self.source_session()
        real_get = self.anki.get_note

        def mismatched(note_id):
            note = real_get(note_id)
            assert note is not None
            note["fields"]["en_word"]["value"] = "wrong"
            return note

        with patch.object(self.anki, "get_note", side_effect=mismatched):
            with self.assertRaisesRegex(ServiceError, "field en_word"):
                self.service.create_custom_card(
                    session["id"], "English", "Basic", {"en_word": "take"}
                )
        self.assertEqual(self.service.session(session["id"])["completedCount"], 0)
        self.assertEqual(self.words.read_bytes(), self.original)

    def test_cleanup_pending_keeps_session_item(self):
        session = self.source_session()
        with patch.object(
            self.service.sessions, "complete_current", side_effect=OSError("disk busy")
        ):
            result = self.service.commit_current(session["id"], "create", [], None)
        self.assertTrue(result["cleanupPending"])
        self.assertEqual(result["session"]["current"]["id"], session["current"]["id"])
        result = self.service.commit_current(session["id"], "create", [], None)
        self.assertFalse(result["cleanupPending"])
        self.assertEqual(self.anki.add_calls, 1)
        self.assertEqual(self.words.read_bytes(), b"\r\nkeep  this\r\n take \r\nlast")

    def test_source_save_consumes_original_form_and_preserves_other_occurrences(self):
        self.words.write_bytes(b"causes\ncause\ncauses\n")
        session = self.source_session()
        from external_apis.diki_api import DikiLookup

        self.service.diki.lookup.return_value = DikiLookup(
            "cause", [{"translations": ["przyczyna"], "examples": []}], []
        )
        lookup = self.service.lookup_current(
            session["id"], "cause", entry_id=session["current"]["id"]
        )
        self.assertEqual(lookup["sourceWord"], "causes")
        draft = self.service.session(session["id"])["draft"]
        draft["groups"][0][0]["selected"] = True
        self.service.update_current_draft(session["id"], draft, entry_id=session["current"]["id"])
        result = self.service.commit_current(
            session["id"], "create", [], None, entry_id=session["current"]["id"]
        )
        self.assertTrue(result["verified"])
        self.assertEqual(self.anki.notes[123]["fields"]["en_word"]["value"], "cause")
        self.assertEqual(self.words.read_bytes(), b"cause\ncauses\n")

    def test_source_edit_during_lookup_does_not_attach_draft_to_new_entry(self):
        session = self.source_session()

        def lookup(_word):
            from external_apis.diki_api import DikiLookup

            self.words.write_bytes(b"replacement\nlast\n")
            return DikiLookup("take", [{"translations": ["brać"], "examples": []}], [])

        self.service.diki.lookup.side_effect = lookup
        with self.assertRaises(ServiceError) as error:
            self.service.lookup_current(session["id"], entry_id=session["current"]["id"])
        self.assertEqual(error.exception.status_code, 409)
        current = self.service.session(session["id"])
        self.assertEqual(current["current"]["word"], "replacement")
        self.assertEqual(current["draft"], {})
        self.assertEqual(self.anki.add_calls, 0)

    def test_source_edit_during_audio_preparation_prevents_note_creation(self):
        session = self.source_session()

        def audio(_word):
            self.words.write_bytes(b"replacement\nlast\n")
            raise NoAudio("No audio")

        self.service.diki.fetch_audio.side_effect = audio
        with self.assertRaises(ServiceError):
            self.service.commit_current(
                session["id"], "create", [], None, entry_id=session["current"]["id"]
            )
        self.assertEqual(self.anki.add_calls, 0)
        self.assertEqual(self.words.read_bytes(), b"replacement\nlast\n")

    def test_book_save_does_not_clean_matching_words_from_main_source(self):
        session = self.source_session()
        main = self.root / "words_to_add.txt"
        main.write_bytes(b"take\nother\n")
        self.service.commit_current(
            session["id"], "create", [], None, entry_id=session["current"]["id"]
        )
        self.assertEqual(main.read_bytes(), b"take\nother\n")
        self.assertEqual(self.words.read_bytes(), b"\r\nkeep  this\r\n take \r\nlast")

    def test_stale_save_request_fails_before_any_anki_write(self):
        session = self.source_session()
        entry_id = session["current"]["id"]
        self.service.discard_current(session["id"], entry_id=entry_id)
        with self.assertRaises(ServiceError) as error:
            self.service.commit_current(session["id"], "create", [], None, entry_id=entry_id)
        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(self.anki.add_calls, 0)
        self.assertEqual(self.words.read_bytes(), b"\r\nkeep  this\r\n take \r\nlast")

    def test_changed_source_before_save_retains_file_and_never_writes_anki(self):
        session = self.source_session()
        self.words.write_bytes(b"different\nword\n")
        with self.assertRaises(ServiceError):
            self.service.commit_current(
                session["id"], "create", [], None, entry_id=session["current"]["id"]
            )
        self.assertEqual(self.anki.add_calls, 0)
        self.assertEqual(self.words.read_bytes(), b"different\nword\n")

    def test_source_readback_request_failure_warns_and_advances(self):
        session = self.source_session()
        self.anki.bad_read = True
        result = self.service.commit_current(
            session["id"], "create", [], None, entry_id=session["current"]["id"]
        )
        self.assertFalse(result["verified"])
        self.assertTrue(result["acknowledged"])
        self.assertIn("notesInfo", result["confirmationWarning"])
        self.assertIn("Read-back unavailable", result["confirmationWarning"])
        self.assertEqual(result["session"]["current"]["word"], "keep  this")
        saved = self.store.get(result["saveId"])
        self.assertEqual(saved["state"], "acknowledged")
        self.assertIsNone(saved["verified_at"])
        self.assertIsNone(saved["observed_json"])
        self.assertEqual(self.anki.add_calls, 1)
        self.assertEqual(self.words.read_bytes(), b"\r\nkeep  this\r\n take \r\nlast")

    def test_acknowledged_custom_creation_warns_and_empties_last_source_entry(self):
        self.words.write_bytes(b"take\n")
        session = self.source_session()
        self.anki.bad_read = True
        result = self.service.create_custom_card(
            session["id"], "English", "Basic", {"en_word": "take"}
        )
        self.assertFalse(result["verified"])
        self.assertIn("notesInfo", result["confirmationWarning"])
        self.assertIsNone(result["session"]["current"])
        self.assertEqual(self.words.read_bytes(), b"")

    def test_card_request_failure_names_unverified_deck_placement(self):
        session = self.source_session()

        def unavailable(_note_id):
            self.anki.last_error = "card lookup timed out"
            return []

        with patch.object(self.anki, "get_note_cards", side_effect=unavailable):
            result = self.service.commit_current(session["id"], "create", [], None)
        self.assertFalse(result["verified"])
        self.assertIn("findCards/cardsInfo", result["confirmationWarning"])
        self.assertIn("card lookup timed out", result["confirmationWarning"])
        self.assertIn("Deck placement could not be verified", result["confirmationWarning"])
        self.assertFalse(result["cleanupPending"])

    def test_anki_unavailable_immediately_after_creation_warns_about_profile_request(self):
        session = self.source_session()
        real_invoke = self.anki.invoke

        def unavailable_after_creation(action, **params):
            if action == "getActiveProfile" and self.anki.add_calls:
                self.anki.last_error = "Anki connection refused"
                return None
            return real_invoke(action, **params)

        with patch.object(self.anki, "invoke", side_effect=unavailable_after_creation):
            result = self.service.commit_current(session["id"], "create", [], None)
        self.assertIn("getActiveProfile", result["confirmationWarning"])
        self.assertIn("Anki connection refused", result["confirmationWarning"])
        self.assertEqual(result["removedLines"], 1)

    def test_known_content_mismatch_cannot_later_be_bypassed_by_unavailable_fetch(self):
        session = self.source_session()
        real_get = self.anki.get_note

        def mismatched(note_id):
            note = real_get(note_id)
            assert note is not None
            note["fields"]["pl_translation"]["value"] = "wrong"
            return note

        with patch.object(self.anki, "get_note", side_effect=mismatched):
            with self.assertRaisesRegex(ServiceError, "field pl_translation"):
                self.service.commit_current(session["id"], "create", [], None)
        self.anki.bad_read = True
        with self.assertRaisesRegex(ServiceError, "notesInfo"):
            self.service.commit_current(session["id"], "create", [], None)
        self.assertEqual(self.words.read_bytes(), self.original)
        self.assertEqual(self.anki.add_calls, 1)

    def test_known_mismatch_is_reported_before_a_later_deck_request_can_fail(self):
        self.anki.add_note("English", "Basic", {"en_word": "wrong"})
        with patch.object(self.anki, "get_note_cards") as cards:
            with self.assertRaisesRegex(VerificationError, "field en_word"):
                self.store.compare(
                    self.anki,
                    123,
                    {"fields": {"en_word": "take"}, "modelName": "Basic", "deckName": "English"},
                )
        cards.assert_not_called()

    def test_profile_change_still_keeps_source_entry(self):
        session = self.source_session()
        real_add = self.anki.add_note

        def changed_profile(*args):
            note_id = real_add(*args)
            self.anki.profile = "Another profile"
            return note_id

        with patch.object(self.anki, "add_note", side_effect=changed_profile):
            with self.assertRaisesRegex(ServiceError, "profile changed"):
                self.service.commit_current(session["id"], "create", [], None)
        self.assertEqual(self.words.read_bytes(), self.original)

    def test_successful_readback_reporting_missing_note_or_wrong_deck_is_not_a_warning(self):
        for problem in ("missing note", "wrong deck"):
            with self.subTest(problem=problem):
                # Separate stores avoid replaying the earlier subcase's failed save.
                directory = tempfile.TemporaryDirectory()
                self.addCleanup(directory.cleanup)
                root = Path(directory.name)
                self.words = root / "words.txt"
                self.words.write_bytes(self.original)
                self.store = WordCompletion(root / "test.sqlite3", self.words)
                self.service.completions = self.store
                session = self.source_session()
                if problem == "missing note":
                    with patch.object(self.anki, "get_note", return_value=None):
                        with self.assertRaisesRegex(ServiceError, "not found on read-back"):
                            self.service.commit_current(session["id"], "create", [], None)
                else:
                    with patch.object(
                        self.anki,
                        "get_note_cards",
                        return_value=[{"cardId": 1230, "deckName": "Wrong deck"}],
                    ):
                        with self.assertRaisesRegex(ServiceError, "deck"):
                            self.service.commit_current(session["id"], "create", [], None)
                self.assertEqual(self.words.read_bytes(), self.original)

    def test_update_confirmation_request_failure_still_keeps_source_entry(self):
        session = self.source_session()
        self.anki.add_note("English", "Basic", {"en_word": "take"})
        self.service.sessions.replace_current_draft(
            session["id"], {**session["draft"], "existingNoteId": 123}
        )
        real_update = self.anki.update_note_fields

        def updated_then_unavailable(*args):
            real_update(*args)
            self.anki.bad_read = True

        with patch.object(self.anki, "update_note_fields", side_effect=updated_then_unavailable):
            with self.assertRaisesRegex(ServiceError, "notesInfo"):
                self.service.commit_current(session["id"], "update", [], None)
        self.assertEqual(self.words.read_bytes(), self.original)

    def test_removal_retry_survives_restart_and_never_calls_anki_or_creates_again(self):
        session = self.source_session()
        self.anki.bad_read = True
        with patch.object(
            self.service.sessions, "complete_current", side_effect=OSError("disk busy")
        ):
            result = self.service.commit_current(session["id"], "create", [], None)
        self.assertTrue(result["cleanupPending"])
        self.assertIn("disk busy", result["cleanupWarning"])
        self.assertNotIn("verified;", result["cleanupWarning"])
        self.assertEqual(result["session"]["pendingRemoval"]["noteId"], 123)
        self.service.sessions = SessionStore(self.store.db_path, self.root)
        self.service.completions = WordCompletion(self.store.db_path, self.words)
        self.service.anki = Mock()
        reopened = self.service.session(session["id"])
        self.assertIn("notesInfo", reopened["pendingRemoval"]["confirmationWarning"])
        append_word(self.words, "concurrent capture")
        retried = self.service.retry_source_removal(
            session["id"], entry_id=session["current"]["id"]
        )
        self.assertFalse(retried["cleanupPending"])
        self.assertFalse(retried["verified"])
        self.assertEqual(
            self.words.read_bytes(), b"\r\nkeep  this\r\n take \r\nlast\nconcurrent capture\n"
        )
        self.assertEqual(self.anki.add_calls, 1)
        self.assertEqual(self.service.anki.mock_calls, [])

    def test_repeat_create_after_removal_failure_ignores_changed_draft_and_anki_outage(self):
        session = self.source_session()
        with patch.object(
            self.service.sessions, "complete_current", side_effect=OSError("disk busy")
        ):
            self.service.commit_current(session["id"], "create", [], None)
        self.service.sessions.replace_current_draft(
            session["id"], {"word": "different", "groups": []}
        )
        self.service.anki = Mock()
        result = self.service.commit_current(session["id"], "create", [], None)
        self.assertFalse(result["cleanupPending"])
        self.assertTrue(result["verified"])
        self.assertEqual(self.service.anki.mock_calls, [])

    def test_separate_source_entries_do_not_replay_each_others_save_intents(self):
        self.words.write_bytes(b"take\ntake\n")
        session = self.source_session()
        self.service.commit_current(session["id"], "create", [], None)
        next_session = self.service.session(session["id"])
        self.service.sessions.replace_current_draft(
            session["id"],
            {
                **session["draft"],
                "entryId": next_session["current"]["id"],
                "existingNoteId": 123,
            },
        )
        self.service.commit_current(session["id"], "update", [], None)
        self.assertEqual(self.anki.add_calls, 1)
        self.assertEqual(self.words.read_bytes(), b"")
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM word_saves").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM source_resolutions").fetchone()[0], 2)

    def test_source_cleanup_failure_after_replace_does_not_resave_on_restart(self):
        session = self.source_session()
        with patch.object(self.service.sessions, "_finalize", side_effect=OSError("crash")):
            result = self.service.commit_current(session["id"], "create", [], None)
        self.assertTrue(result["cleanupPending"])
        self.service.sessions = SessionStore(self.store.db_path, self.root)
        with self.assertRaises(ServiceError):
            self.service.commit_current(
                session["id"], "create", [], None, entry_id=session["current"]["id"]
            )
        self.assertEqual(self.anki.add_calls, 1)
        self.assertEqual(self.words.read_bytes(), b"\r\nkeep  this\r\n take \r\nlast")

    def test_explicit_legacy_resume_does_not_bulk_clean_interactive_verified_saves(self):
        session = self.source_session()
        with patch.object(
            self.service.sessions, "complete_current", side_effect=OSError("disk busy")
        ):
            self.service.commit_current(session["id"], "create", [], None)
        result = clean(self.anki, self.store, resume=True)
        self.assertEqual(result["verifiedWords"], 0)
        self.assertEqual(self.words.read_bytes(), self.original)

    def test_legacy_cleanup_confirms_notes_and_archives_duplicates(self):
        self.anki.add_note("English", "Basic", {"en_word": "take"}, [])
        result = clean(self.anki, self.store)
        self.assertEqual(result["verifiedWords"], 1)
        self.assertEqual(result["removedLines"], 2)
        self.assertEqual(clean(self.anki, self.store)["verifiedWords"], 0)

    def test_profile_change_before_verification_retains_list(self):
        save, _ = self.store.prepare("Different profile", "take", {}, "create", note_id=123)
        with self.assertRaisesRegex(VerificationError, "profile changed"):
            self.store.verify(self.anki, save["id"])
        self.assertEqual(self.words.read_bytes(), self.original)

    def test_unverified_operations_cannot_remove_lines(self):
        save, _ = self.store.prepare("Test profile", "take", {}, "create")
        with self.assertRaises(VerificationError):
            self.store.cleanup([save["id"]])
        self.assertEqual(self.words.read_bytes(), self.original)

    def test_bom_is_preserved_when_first_line_is_removed(self):
        self.words.write_bytes(b"\xef\xbb\xbfTake\r\nkeep\r\n")
        self.commit()
        self.assertEqual(self.words.read_bytes(), b"\xef\xbb\xbfkeep\r\n")

    def test_concurrent_append_waits_for_cleanup_and_is_not_lost(self):
        entered = threading.Event()
        appended = threading.Event()
        threads = []

        def append():
            entered.set()
            append_word(self.words, "new word")
            appended.set()

        def delayed_write(path, content):
            if path == self.words:
                thread = threading.Thread(target=append)
                threads.append(thread)
                thread.start()
                self.assertTrue(entered.wait(2))
                self.assertFalse(appended.wait(0.05))
            atomic_write(path, content)

        with patch("backend.word_completion.atomic_write", side_effect=delayed_write):
            self.commit()
        for thread in threads:
            thread.join(3)
            self.assertFalse(thread.is_alive())
        self.assertTrue(appended.is_set())
        self.assertTrue(self.words.read_bytes().endswith(b"last\nnew word\n"))
        self.assertFalse(append_word(self.words, "new   word"))
