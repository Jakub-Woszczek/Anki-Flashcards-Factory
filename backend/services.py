import base64
import binascii
import hashlib
import html
import json
import re
import sqlite3
import threading
import time
from collections import Counter
from functools import wraps
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urlsplit

from backend.image_workflow import ImageWorkflow
from backend.note_index import NotesDatabase
from backend.routing import NORMAL_MAPPING, NORMAL_MODEL, DeckRouting, RoutingError
from backend.sentence_examples import selected_sentence_field
from backend.storage import SessionStore, SourceChanged
from backend.verb_forms import MAPPING as VERB_MAPPING
from backend.verb_forms import MODEL as VERB_MODEL
from backend.verb_forms import selected_forms
from backend.word_completion import VerificationError, WordCompletion
from external_apis.anki_connect import AnkiConnect
from external_apis.diki_api import DikiApi
from external_apis.diki_entries import MatchingHeadword
from external_apis.diki_resources import ResourceError
from external_apis.diki_verb_forms import form_audio_html, render_forms, restore_sources
from external_apis.diki_verb_forms import select_forms as draft_forms
from external_apis.gemini_api import GeminiBot

if TYPE_CHECKING:
    from backend.remote_preparation import RemotePreparation

SYNC_COOLDOWN_SECONDS = 10


class ServiceError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def source_action(method):
    @wraps(method)
    def guarded(self, session_id, *args, entry_id=None, **kwargs):
        try:
            with self.sessions.lock():
                self.sessions.require_current(session_id, entry_id)
                return method(self, session_id, *args, entry_id=entry_id, **kwargs)
        except KeyError as error:
            raise ServiceError("Source workspace was not found", 404) from error
        except SourceChanged as error:
            raise ServiceError(str(error), 409) from error
        except VerificationError as error:
            raise ServiceError(str(error), 503) from error
        except (OSError, UnicodeError, sqlite3.Error) as error:
            raise ServiceError(
                f"Source operation failed; reload before continuing. {error}", 503
            ) from error

    return guarded


class FactoryService(ImageWorkflow):
    def __init__(self):
        self.sessions = SessionStore()
        self.routing = DeckRouting(self.sessions.path)
        self.notes = NotesDatabase()
        self.completions = WordCompletion()
        self.diki = DikiApi()
        self.anki = AnkiConnect()
        self.gemini = GeminiBot()
        self._sync_lock = threading.Lock()
        self._sync_dirty = False
        self._last_sync_at: float | None = None
        self._sync_error: str | None = None
        self.remote_preparation: RemotePreparation | None = None
        self.images = None
        self._image_lock = threading.Lock()

    def _ensure_sync_state(self):
        # Some focused tests construct the service without __init__.
        if not hasattr(self, "_sync_lock"):
            self._sync_lock = threading.Lock()
            self._sync_dirty = False
            self._last_sync_at = None
            self._sync_error = None

    def _sync_now(self) -> float:
        clock = getattr(self, "_sync_clock", time.monotonic)
        return clock()

    def _sync_locked(self) -> dict[str, Any]:
        synced = self.anki.sync()
        self._last_sync_at = self._sync_now()
        if synced:
            self._sync_dirty = False
            self._sync_error = None
            return {"synced": True, "syncPending": False}

        self._sync_error = self.anki.last_error or "Anki could not synchronize with AnkiWeb"
        return {"synced": False, "syncPending": True, "syncWarning": self._sync_error}

    def _sync_after_mutation(self) -> dict[str, Any]:
        """Sync at most once per cooldown window after successful Anki changes."""
        self._ensure_sync_state()
        with self._sync_lock:
            self._sync_dirty = True
            if (
                self._last_sync_at is not None
                and self._sync_now() - self._last_sync_at < SYNC_COOLDOWN_SECONDS
            ):
                result: dict[str, Any] = {"synced": False, "syncPending": True}
                if self._sync_error:
                    result["syncWarning"] = self._sync_error
                return result
            return self._sync_locked()

    def flush_sync(self) -> dict[str, Any]:
        """Synchronize pending changes immediately, including during shutdown."""
        self._ensure_sync_state()
        with self._sync_lock:
            if not self._sync_dirty:
                return {"synced": False, "syncPending": False}
            return self._sync_locked()

    @staticmethod
    def _translation_groups(
        translations: list[list[str]], meanings=None
    ) -> list[list[dict[str, Any]]]:
        groups = []
        for index, group in enumerate(translations):
            source = meanings[index].get("source") if meanings else None
            items = [
                {
                    "original": translation,
                    "value": translation,
                    "selected": False,
                    **({"source": source} if source else {}),
                }
                for translation in group
            ]
            items.append({"original": "<br>", "value": "<br>", "selected": False, "isBreak": True})
            groups.append(items)
        return groups

    @staticmethod
    def _normalize_word(word: str) -> str:
        return NotesDatabase.normalize_word(word)

    @staticmethod
    def _normalize_anki_field_value(value: str) -> str:
        text = re.sub(r"<[^>]+>", " ", html.unescape(value))
        return " ".join(text.replace("\xa0", " ").split())

    @staticmethod
    def _draft_word(draft: dict[str, Any], current: dict[str, Any]) -> str:
        word = draft.get("resolvedWord") or draft.get("word") or current.get("word")
        if not isinstance(word, str) or not word.strip():
            raise ServiceError("The current word is missing")
        return " ".join(word.split())

    @staticmethod
    def _selected_translation_groups(draft: dict[str, Any]) -> list[list[str]]:
        groups = draft.get("groups", [])
        if not isinstance(groups, list):
            raise ServiceError("Translation groups must be a list")

        selected = []
        for group in groups:
            if not isinstance(group, list):
                continue
            values = []
            for translation in group:
                if not isinstance(translation, dict) or not translation.get("selected"):
                    continue
                value = translation.get("value")
                if isinstance(value, str) and value.strip():
                    values.append(value.strip())
            if values:
                selected.append(values)
        return selected

    @staticmethod
    def translation_html(selected_groups: list[list[str]]) -> str:
        output = ""
        previous_wants_break = False
        for group in selected_groups:
            wants_break = "<br>" in group
            values = [value for value in group if value != "<br>"]
            if not values:
                continue
            if output:
                output += "<br>\n" if previous_wants_break else ", "
            output += ", ".join(html.escape(value) for value in values)
            previous_wants_break = wants_break
        return output

    @staticmethod
    def _audio_filename(word: str) -> str:
        safe_word = re.sub(r'[<>:"/\\|?*\0]', "", word)
        # Anki media on the owner's Mac can be case-insensitive (Polish/polish).
        if word != word.lower():
            safe_word += "-" + hashlib.sha256(word.encode()).hexdigest()[:12]
        return f"{safe_word}.mp3"

    def _find_existing_note_id(
        self,
        word: str,
        session: dict[str, Any],
        *,
        case_sensitive: bool = False,
        matching_headwords=None,
    ) -> int | None:
        if matching_headwords:
            for headword in matching_headwords:
                note_id = self._find_existing_note_id(
                    headword["word"], session, case_sensitive=headword["caseSensitive"]
                )
                if self.anki.last_error:
                    raise ServiceError(
                        f"Could not check existing Anki notes: {self.anki.last_error}", 503
                    )
                if note_id is not None:
                    return note_id
            return None
        indexed_note_id = self.notes.get_note_id(word)
        mapping = session.get("fieldMapping", {})
        english_field = mapping.get("englishField")
        if not isinstance(english_field, str) or not english_field:
            return None

        candidate_ids = self.anki.find_notes_by_field(english_field, word)
        if self.anki.last_error:
            return None
        normalized_word = self._normalize_word(word)
        if isinstance(indexed_note_id, int) and indexed_note_id not in candidate_ids:
            candidate_ids = [*candidate_ids, indexed_note_id]
        matches = []
        for note in self.anki.notes_info(candidate_ids):
            field = note.get("fields", {}).get(english_field, {})
            value = self._normalize_anki_field_value(field.get("value", ""))
            if self._normalize_word(value) != normalized_word:
                continue
            matches.append((value, note))
        if self.anki.last_error:
            return None
        exact = [note for value, note in matches if value == word]
        candidates = exact or (
            [note for _, note in matches]
            if not case_sensitive and len({value for value, _ in matches}) == 1
            else []
        )
        if not candidates:
            return None
        note_id = candidates[0].get("noteId")
        stored_word = self._normalize_anki_field_value(
            candidates[0].get("fields", {}).get(english_field, {}).get("value", "")
        )
        if isinstance(note_id, int) and not self.notes.is_in_db(stored_word):
            self.notes.add_word(note_id, stored_word)
        return note_id if isinstance(note_id, int) else None

    def session(self, session_id: str):
        try:
            session = self.sessions.get_session(session_id)
            if getattr(self, "completions", None) and session.get("current"):
                save = self.completions.completed_for_entry(session_id, session["current"]["id"])
                if save:
                    session["pendingRemoval"] = self._source_save_result(save)
            session["deckName"] = None
            session["modelName"] = session["modelName"] or NORMAL_MODEL
            session["fieldMapping"] = session["fieldMapping"] or dict(NORMAL_MAPPING)
            return session
        except KeyError as error:
            raise ServiceError("Session was not found", 404) from error
        except SourceChanged as error:
            raise ServiceError(str(error), 409) from error
        except (OSError, UnicodeError) as error:
            raise ServiceError(f"Could not read source file: {error}", 503) from error

    def list_sessions(self):
        return [{**s, "deckName": None} for s in self.sessions.list_sessions()]

    def routing_settings(self):
        return self.routing.settings(self.anki, [s["source"] for s in self.list_sessions()])

    def save_routing(self, request):
        return self.routing.save(
            self.anki,
            [s["source"] for s in self.list_sessions()],
            request.profile,
            request.revision,
            request.globalRules,
            request.sourceRules,
        )

    def resolve_routing(self, source, model, override=None):
        return self.routing.resolve(self.anki, source, model, override)

    def update_session(self, session_id: str, **values):
        try:
            return self.sessions.update_session(session_id, **values)
        except KeyError as error:
            raise ServiceError("Session was not found", 404) from error
        except SourceChanged as error:
            raise ServiceError(str(error), 409) from error
        except (OSError, UnicodeError) as error:
            raise ServiceError(f"Could not read source file: {error}", 503) from error

    @source_action
    def lookup_current(
        self,
        session_id: str,
        requested_word: str | None = None,
        *,
        entry_id: str | None = None,
        headword: str | None = None,
        preserve_draft: bool = False,
    ):
        session = self.sessions.require_current(session_id, entry_id)
        current = session["current"]
        if not current:
            raise ServiceError("This session is complete", 409)
        if session["mode"] != "add" and not requested_word:
            return self.existing_note(session_id)

        raw_word = current.get("word") or requested_word
        if not raw_word:
            raise ServiceError("Provide the English word to refresh Diki translations")
        query = " ".join((requested_word or raw_word).split())
        previous = session.get("draft") or {}
        if preserve_draft and previous.get("resolvedWord"):
            query = previous.get("lookupQuery") or previous["resolvedWord"]
            headword = previous["resolvedWord"]
        try:
            result = (
                self.diki.lookup(query, headword=headword)
                if headword is not None
                else self.diki.lookup(query)
            )
        except ResourceError as error:
            raise ServiceError(str(error), 503) from error
        word = result.word or query
        existing_note_id = current.get("noteId") or (
            self._find_existing_note_id(
                word,
                self._card_target(session, previous if preserve_draft else {}),
                case_sensitive=result.case_sensitive,
                matching_headwords=result.matching_headwords,
            )
            if result.word
            else None
        )
        draft = {
            **(previous if preserve_draft else {}),
            "entryId": current["id"],
            "sourceWord": raw_word,
            "word": word,
            "resolvedWord": result.word,
            "lookupQuery": query,
            "caseSensitive": result.case_sensitive,
            "matchingHeadwords": result.matching_headwords,
            "groups": restore_sources(previous.get("groups", []), result.meanings)
            if preserve_draft
            else self._translation_groups(result.translations, result.meanings),
            "verbFormsVersion": 1,
            "tags": previous.get("tags", []) if preserve_draft else [],
            "existingNoteId": existing_note_id,
            "existingModelName": self._existing_verb_model(existing_note_id, result.meanings),
            "dikiImages": getattr(result, "images", []),
            "dikiImageBundles": getattr(result, "image_bundles", []),
        }
        if existing_note_id:
            draft["selectedImage"] = None
        self.sessions.replace_current_draft(session_id, draft, current["id"])
        return {
            "entryId": current["id"],
            "sourceWord": raw_word,
            "word": word,
            "resolvedWord": result.word,
            "caseSensitive": result.case_sensitive,
            "exactMatch": bool(result.meanings),
            "groups": draft["groups"],
            "verbFormsVersion": 1,
            "suggestions": result.suggestions,
            **self._lookup_classification(result, query),
            "existingNoteId": existing_note_id,
            "existingModelName": draft["existingModelName"],
            "draft": draft if preserve_draft else None,
            "dikiImages": draft["dikiImages"],
            "dikiImageBundles": draft["dikiImageBundles"],
        }

    @staticmethod
    def _lookup_classification(result, query):
        return {
            "lookupQuery": query,
            "pageKind": result.page.kind if result.page else None,
            "entryChoices": result.entry_choices,
            "relatedEntries": result.related_entries,
            "matchingHeadwords": result.matching_headwords,
        }

    @source_action
    def update_current_draft(
        self, session_id: str, draft: dict[str, Any], *, entry_id: str | None = None
    ):
        session = self.sessions.require_current(session_id, entry_id)
        if not session["current"]:
            raise ServiceError("This session is complete", 409)
        self._draft_word(draft, session["current"])
        draft = {
            **draft,
            "entryId": session["current"]["id"],
            "sourceWord": session["current"]["word"],
        }
        previous = session.get("draft") or {}
        # Selection/discovery is server-owned; stale autosaves cannot replace or forge it.
        for key in ("selectedImage", "dikiImages", "dikiImageBundles"):
            draft[key] = previous.get(key)
        if previous.get("resolvedWord"):
            for key in (
                "word",
                "resolvedWord",
                "lookupQuery",
                "caseSensitive",
                "matchingHeadwords",
                "existingNoteId",
                "existingModelName",
            ):
                draft[key] = previous.get(key)
        return self.sessions.replace_current_draft(session_id, draft, session["current"]["id"])

    @staticmethod
    def _card_target(session: dict[str, Any], draft: dict[str, Any]) -> dict[str, Any]:
        override = draft.get("targetOverride")
        if not isinstance(override, dict):
            override = {}
        override_mapping = override.get("fieldMapping")
        target = {
            "deckName": override.get("deckName") or session["deckName"],
            "modelName": override.get("modelName") or session.get("modelName") or NORMAL_MODEL,
            "fieldMapping": override_mapping
            if isinstance(override_mapping, dict)
            else session.get("fieldMapping") or dict(NORMAL_MAPPING),
            "isOverride": bool(
                override.get("deckId") or override.get("deckName") or override.get("modelName")
            ),
        }
        if draft.get("existingModelName") == VERB_MODEL and not override.get("modelName"):
            target.update(modelName=VERB_MODEL, fieldMapping=dict(VERB_MAPPING))
        forms, _ = draft_forms(draft.get("groups", []))
        if (
            not draft.get("existingNoteId")
            and session.get("mode") != "review"
            and (
                not override.get("modelName")
                and target["modelName"] in {NORMAL_MODEL, VERB_MODEL}
                and forms
            )
        ):
            target.update(modelName=VERB_MODEL, fieldMapping=dict(VERB_MAPPING))
        if draft.get("selectedImage"):
            from external_apis.image_resources import IMAGE_MAPPING, IMAGE_MODEL

            if draft.get("existingNoteId") or session.get("mode") == "review":
                raise ServiceError("Image-note conversion is only available for new notes", 409)
            if target["modelName"] != VERB_MODEL:
                target.update(
                    modelName=IMAGE_MODEL, fieldMapping=dict(IMAGE_MAPPING), isOverride=True
                )
        return target

    def _creation_target(self, session, draft, token=None):
        pending = self._pending_target(session)
        if pending:
            return pending
        target = self._card_target(session, draft)
        target.update(
            self.resolve_routing(
                session.get("source"), target["modelName"], draft.get("targetOverride")
            )
        )
        DeckRouting.check_token(target, token)
        return target

    def _pending_target(self, session, reason="create"):
        if not session.get("id") or not session.get("current"):
            return None
        pending = self.completions.inflight_for_entry(session["id"], session["current"]["id"])
        if pending:
            if pending["reason"] != reason:
                raise ServiceError(
                    f"Finish the earlier {pending['reason']} save for this entry before switching actions",
                    409,
                )
            if self.completions.profile(self.anki) != pending["profile"]:
                raise ServiceError("Anki profile differs from the unfinished save", 409)
            return json.loads(pending["intent_json"]).get("target")
        return None

    def _update_target(self, session, draft, token=None):
        pending = self._pending_target(session, "update")
        if pending:
            return pending
        target = self._card_target(session, draft)
        target.update(
            self.resolve_routing(
                session.get("source"), target["modelName"], draft.get("targetOverride")
            )
        )
        DeckRouting.check_token(target, token)
        return target

    def _field_payload(
        self,
        session: dict[str, Any],
        draft: dict[str, Any],
        *,
        include_audio: bool = True,
    ) -> tuple[dict[str, str], str, list[list[str]]]:
        target = self._card_target(session, draft)
        mapping = target["fieldMapping"]
        english_field = mapping.get("englishField")
        translation_field = mapping.get("translationField")
        audio_field = mapping.get("audioField")
        if not english_field or not translation_field:
            raise ServiceError("Configure the English and translation fields before previewing")

        word = self._draft_word(draft, session["current"])
        selected_groups = self._selected_translation_groups(draft)
        translation_html = self.translation_html(selected_groups)
        fields = {english_field: word, translation_field: translation_html}
        additional_fields = mapping.get("additionalFields", {})
        if isinstance(additional_fields, dict):
            fields.update(
                {key: str(value) for key, value in additional_fields.items() if value is not None}
            )
        if audio_field:
            fields[audio_field] = f"[sound:{self._audio_filename(word)}]" if include_audio else ""
        if selection := draft.get("selectedImage"):
            self._check_diki_image(
                selection["id"], word, self._eligible_diki_urls(draft, selected_groups)
            )
            fields["image"] = self.image_resources().media_gallery_html([(selection, word, None)])
        from external_apis.image_resources import IMAGE_MODEL

        if target["modelName"] in {NORMAL_MODEL, VERB_MODEL, IMAGE_MODEL}:
            sentences, sentence_issues = selected_sentence_field(self.diki, draft, word)
            # A cache miss is not evidence that an existing manually curated field
            # should be erased. New notes still receive an empty field value.
            if not (draft.get("existingNoteId") and "source_html_unavailable" in sentence_issues):
                fields["sentences"] = sentences
        if target["modelName"] == VERB_MODEL:
            forms, _ = selected_forms(self.diki, draft)
            fields["verb_forms"] = render_forms(forms, self._form_audio_reference)
        return fields, translation_html, selected_groups

    def _form_audio_reference(self, urls):
        if not isinstance(self.diki, DikiApi):
            return ""
        cached = self.diki.resources.cached_form_audio(urls)
        return " " + form_audio_html(self._form_audio_filename(cached[0])) if cached else ""

    def _existing_verb_model(self, note_id, meanings):
        if note_id and any(meaning.get("source") for meaning in meanings):
            note = self.anki.get_note(note_id)
            if note and note.get("modelName") == VERB_MODEL:
                return VERB_MODEL
        return None

    @staticmethod
    def _form_audio_filename(key):
        return "verb-" + key.split(":", 1)[1] + ".mp3"

    def _store_form_audio(self, forms):
        media = {}

        def store(urls):
            cached = self.diki.resources.cached_form_audio(urls)
            if cached is None:
                return ""
            key, content = cached
            filename = self._form_audio_filename(key)
            if filename not in media:
                stored = self.anki.store_media_file(filename, content)
                if stored != filename or self.anki.last_error:
                    return ""
                media[filename] = {
                    "filename": filename,
                    "digest": hashlib.sha256(content).hexdigest(),
                    "size": len(content),
                }
            return " " + form_audio_html(filename)

        return render_forms(forms, store), list(media.values())

    def _validate_schema(self, target: dict[str, Any], fields: dict[str, str]):
        if not target["modelName"]:
            raise ServiceError("Choose an Anki note type before saving")
        schema = self.anki.model_schema(target["modelName"])
        if schema is None:
            raise ServiceError(self.anki.last_error or "Anki note type could not be read", 503)
        unknown_fields = set(fields) - set(schema["fields"])
        if unknown_fields:
            raise ServiceError(
                f"Configured fields are not in model {target['modelName']}: {', '.join(sorted(unknown_fields))}"
            )

    @source_action
    def preview_current(self, session_id: str, *, entry_id: str | None = None):
        session = self.sessions.require_current(session_id, entry_id)
        if not session["current"]:
            raise ServiceError("This session is complete", 409)
        draft = session["draft"]
        if not draft:
            raise ServiceError("Look up or load the current card before previewing")
        fields, translation_html, selected_groups = self._field_payload(session, draft)
        target = (
            self._update_target(session, draft)
            if draft.get("existingNoteId")
            else self._creation_target(session, draft)
        )
        existing_note_id = session["current"].get("noteId") or draft.get("existingNoteId")
        if existing_note_id:
            fields = self._merge_existing_preview_fields(fields, target, existing_note_id)
        return {
            "word": self._draft_word(draft, session["current"]),
            "translationHtml": translation_html,
            "selectedGroups": selected_groups,
            "fields": fields,
            "verbFormsIssues": selected_forms(self.diki, draft)[1],
            "tags": draft.get("tags", []),
            "audioFile": self._audio_filename(self._draft_word(draft, session["current"])),
            "target": target,
            "selectedImage": self.image_resources().selected(
                draft["selectedImage"], self._draft_word(draft, session["current"])
            )
            if draft.get("selectedImage")
            else None,
        }

    def _merge_existing_preview_fields(self, proposed, target, note_id):
        note = self.anki.get_note(note_id)
        if not note:
            raise ServiceError(self.anki.last_error or "The existing note could not be read", 503)
        schema = self.anki.model_schema(target["modelName"])
        if schema is None:
            raise ServiceError(
                self.anki.last_error or "The target note type could not be read", 503
            )
        current = {
            name: value.get("value", "")
            for name, value in note.get("fields", {}).items()
            if isinstance(value, dict)
        }
        fields = {
            name: self._preview_existing_field(name, current.get(name, ""), target)
            for name in schema["fields"]
        }
        fields.update(
            {
                name: self._preview_existing_field(name, value, target)
                for name, value in current.items()
                if name not in fields
            }
        )
        fields.update(
            {
                name: self._preview_existing_field(name, value, target)
                for name, value in proposed.items()
            }
        )
        english_field = target["fieldMapping"].get("englishField")
        if english_field:
            fields[english_field] = self._preview_existing_field(
                english_field, current.get(english_field, ""), target
            )
        return fields

    @staticmethod
    def _preview_existing_field(name, value, target):
        if name != target["fieldMapping"].get("imageField") and name != "image":
            return value

        def proxy_local_image(match):
            source = html.unescape(match.group("src"))
            parsed = urlsplit(source)
            if parsed.scheme or parsed.netloc or "/" in source or "\\" in source:
                return match.group(0)
            url = f"/backend/anki/media?filename={quote(source, safe='')}"
            quote_char = match.group("quote") or '"'
            return f"{match.group('prefix')}{quote_char}{html.escape(url, quote=True)}{quote_char}"

        image_source = re.compile(
            r"(?P<prefix><img\b[^>]*?\bsrc\s*=\s*)(?P<quote>['\"]?)(?P<src>[^'\"\s>]+)(?P=quote)",
            re.IGNORECASE,
        )
        return image_source.sub(proxy_local_image, value)

    def anki_media(self, filename):
        allowed_types = {
            ".gif": (b"GIF", "image/gif"),
            ".jpeg": (b"\xff\xd8\xff", "image/jpeg"),
            ".jpg": (b"\xff\xd8\xff", "image/jpeg"),
            ".png": (b"\x89PNG\r\n\x1a\n", "image/png"),
            ".webp": (b"RIFF", "image/webp"),
        }
        if (
            not isinstance(filename, str)
            or not filename
            or len(filename) > 255
            or "/" in filename
            or "\\" in filename
            or any(ord(char) < 32 for char in filename)
        ):
            raise ServiceError("Invalid Anki media filename", 400)
        extension = f".{filename.rpartition('.')[2].lower()}"
        if extension not in allowed_types:
            raise ServiceError("Invalid Anki media filename", 400)
        encoded = self.anki.invoke("retrieveMediaFile", filename=filename)
        if self.anki.last_error:
            raise ServiceError(self.anki.last_error, 503)
        if not isinstance(encoded, str) or not encoded:
            raise ServiceError("Anki media file was not found", 404)
        if len(encoded) > 20 * 1024 * 1024 * 4 // 3 + 8:
            raise ServiceError("Anki media file exceeds the preview limit", 413)
        try:
            content = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error) as error:
            raise ServiceError("Anki returned invalid media data", 502) from error
        signature, media_type = allowed_types[extension]
        if not content or not content.startswith(signature):
            raise ServiceError("Anki media is not a supported image", 415)
        if extension == ".webp" and content[8:12] != b"WEBP":
            raise ServiceError("Anki media is not a supported image", 415)
        return content, media_type

    def _note_details(self, note_id: int):
        note = self.anki.get_note(note_id)
        if not note:
            raise ServiceError(
                self.anki.last_error or "The indexed Anki note no longer exists", 404
            )
        cards = self.anki.get_note_cards(note_id)
        return {"note": note, "cards": cards}

    def existing_note(self, session_id: str):
        session = self.session(session_id)
        current = session["current"]
        if not current:
            raise ServiceError("This session is complete", 409)

        note_id = current.get("noteId")
        if not note_id:
            note_id = (session["draft"] or {}).get("existingNoteId")
        if not note_id and current.get("word"):
            note_id = self.notes.get_note_id(current["word"])
        if not note_id:
            raise ServiceError("No existing note is associated with this word", 404)

        details = self._note_details(note_id)
        note = details["note"]
        fields = {
            name: self._preview_existing_field(
                name, value["value"], {"fieldMapping": {"imageField": "image"}}
            )
            for name, value in note.get("fields", {}).items()
        }
        response = {
            "noteId": note_id,
            "modelName": note.get("modelName"),
            "fields": fields,
            "tags": note.get("tags", []),
            "cards": details["cards"],
        }
        if session["draft"] and session["fieldMapping"]:
            try:
                target = self._card_target(session, session["draft"])
                proposed, _, _ = self._field_payload(session, session["draft"])
                proposed = self._merge_existing_preview_fields(proposed, target, note_id)
                response["proposedFields"] = proposed
                response["fieldDiff"] = [
                    {
                        "field": name,
                        "existing": fields.get(name, ""),
                        "proposed": value,
                        "changed": fields.get(name, "") != value,
                    }
                    for name, value in proposed.items()
                ]
            except ServiceError:
                pass
        return response

    def _write_audio(self, word: str) -> bool:
        self.diki.last_error = None
        try:
            content = self.diki.fetch_audio(word)
            result = self.anki.store_media_file(self._audio_filename(word), content)
            if result is None:
                self.diki.last_error = (
                    self.anki.last_error or "Anki could not store the downloaded audio"
                )
                return False
            return True
        except (ResourceError, AssertionError, OSError) as error:
            self.diki.last_error = f"Could not prepare Diki audio: {error}"
            return False

    def _perform_commit(
        self,
        target: dict[str, Any],
        fields: dict[str, str],
        tags: list[str],
        remove_tags: list[str],
        action: str,
        existing_note_id: int | None,
        word: str,
        flag: int | None,
        card_id: int | None,
        source_entry: dict[str, Any] | None = None,
        case_sensitive: bool = False,
        matching_headwords: list[MatchingHeadword] | None = None,
        image_selection: dict | None = None,
        verb_forms: list[dict] | None = None,
    ) -> dict[str, Any]:
        english_field = target["fieldMapping"].get("englishField")
        if (
            english_field
            and self._normalize_anki_field_value(fields.get(english_field, "")) != word
        ):
            raise ServiceError(
                "The submitted English field does not match the word; word retained", 409
            )
        intent = {
            "target": target,
            "fields": fields,
            "tags": sorted(tags),
            "removeTags": sorted(remove_tags),
            "action": action,
        }
        if verb_forms is not None:
            intent["fields"] = {**fields, "verb_forms": render_forms(verb_forms)}
            intent["verbForms"] = verb_forms
        if matching_headwords:
            intent["matchingHeadwords"] = matching_headwords
            intent["existingNoteId"] = existing_note_id
        if image_selection:
            intent["imageSelection"] = {key: image_selection[key] for key in ("id", "assetId")}
        if source_entry is not None:
            intent["sourceEntry"] = source_entry
        try:
            with self.completions.lock():
                self._validate_source_entry(source_entry)
                profile = self.completions.profile(self.anki)
                if target.get("profile") is not None and target["profile"] != profile:
                    raise VerificationError("Anki profile changed after destination resolution")
                save, resumed = self.completions.prepare(
                    profile,
                    word,
                    intent,
                    action,
                    expected={"mediaPreparing": True} if action == "create" else None,
                )
                if (
                    resumed
                    and not save["note_id"]
                    and json.loads(save["expected_json"]).get("mediaPreparing")
                ):
                    resumed = False
                if resumed:
                    self.completions.recover(self.anki, save)
                    saved = self.completions.get(save["id"])
                    expected = json.loads(saved["expected_json"])
                    if action == "update":
                        self._apply_existing_update(saved["note_id"], expected, target)
                    result = {
                        "saveId": save["id"],
                        "action": "created" if action == "create" else "updated",
                        "noteId": saved["note_id"],
                        "audioDownloaded": bool(
                            expected.get("fields", {}).get(target["fieldMapping"].get("audioField"))
                        ),
                        "resumed": True,
                    }
                    result.update(self.completions.finish(self.anki, save["id"]))
                    if image_selection:
                        result.update(self.image_usage_result(image_selection, save["id"]))
                    self.notes.load_db()
                    result.update(self._sync_after_mutation())
                    return result
                return self._commit_and_verify(
                    save["id"],
                    target,
                    fields,
                    tags,
                    remove_tags,
                    action,
                    existing_note_id,
                    word,
                    flag,
                    card_id,
                    source_entry,
                    case_sensitive,
                    matching_headwords,
                    image_selection,
                    verb_forms,
                )
        except (VerificationError, OSError, sqlite3.Error) as error:
            raise ServiceError(f"Save not confirmed; word retained. {error}", 503) from error

    def _validate_source_entry(self, source_entry):
        if source_entry is not None:
            self.sessions.require_current(source_entry["sessionId"], source_entry["entryId"])

    def _verified_matching_headwords(self, draft) -> list[MatchingHeadword] | None:
        if not draft.get("matchingHeadwords"):
            return None
        word = self._draft_word(draft, {})
        query = draft.get("lookupQuery") or word
        try:
            # Reparse retained source: client-supplied alternatives cannot authorize an update.
            result = self.diki.lookup(query, headword=word)
        except ResourceError as error:
            raise ServiceError(f"Could not verify Diki entry identity: {error}", 503) from error
        if result.word != word or not result.meanings:
            raise ServiceError("The selected Diki entry could not be verified; word retained", 409)
        return result.matching_headwords

    def _commit_and_verify(
        self,
        save_id,
        target,
        fields,
        tags,
        remove_tags,
        action,
        existing_note_id,
        word,
        flag,
        card_id,
        source_entry,
        case_sensitive=False,
        matching_headwords=None,
        image_selection=None,
        verb_forms=None,
    ):
        image_media = None
        verb_media = []
        if verb_forms is not None:
            expected_profile = self.completions.get(save_id)["profile"]
            if self.completions.profile(self.anki) != expected_profile:
                raise VerificationError("Anki profile changed before verb audio storage")
            fields["verb_forms"], verb_media = self._store_form_audio(verb_forms)
            if self.completions.profile(self.anki) != expected_profile:
                raise VerificationError("Anki profile changed during verb audio storage")
        if image_selection:
            expected_profile = self.completions.get(save_id)["profile"]
            if self.completions.profile(self.anki) != expected_profile:
                raise VerificationError("Anki profile changed before image storage")
            resources = self.image_resources()
            filename, content = resources.media(image_selection, word)
            stored = self.anki.store_media_file(filename, content)
            if (
                not isinstance(stored, str)
                or not stored
                or "/" in stored
                or "\\" in stored
                or self.anki.last_error
            ):
                raise ServiceError(
                    self.anki.last_error
                    or "Anki could not store the selected image; retry or remove it",
                    503,
                )
            if self.completions.profile(self.anki) != expected_profile:
                raise VerificationError("Anki profile changed during image storage")
            fields["image"] = resources.media_gallery_html([(image_selection, word, stored)])
            image_media = {
                "filename": stored,
                "digest": hashlib.sha256(content).hexdigest(),
                "size": len(content),
            }
        audio_downloaded = self._write_audio(word)
        english_field = target["fieldMapping"].get("englishField")
        audio_field = target["fieldMapping"].get("audioField")
        if not audio_downloaded:
            if audio_field:
                fields[audio_field] = ""
            if "noAudio" not in tags:
                tags.append("noAudio")
        else:
            tags = [tag for tag in tags if tag != "noAudio"]
            remove_tags = [*remove_tags, "noAudio"]

        self._validate_source_entry(source_entry)
        if action == "create":
            if matching_headwords:
                existing_note_id = (
                    self._find_existing_note_id(word, target, matching_headwords=matching_headwords)
                    or existing_note_id
                )
            if existing_note_id:
                raise ServiceError(
                    "This word already has an indexed note. Review and update it instead.", 409
                )
            expected = {
                "deckName": target["deckName"],
                "modelName": target["modelName"],
                "englishField": english_field,
                "fields": fields,
                "tags": tags,
                "sourceEntry": source_entry,
            }
            if "deckId" in target:
                expected["deckId"] = target["deckId"]
            if image_media:
                expected["imageMedia"] = image_media
            if verb_media:
                expected["verbMedia"] = verb_media
            self.completions.expect(save_id, expected)
            try:
                DeckRouting.validate_target(self.anki, target)
            except RoutingError:
                # No addNote was submitted; a corrected route may be retried safely.
                self.completions.expect(save_id, {"mediaPreparing": True})
                raise
            note_id = self.anki.add_note(target["deckName"], target["modelName"], fields, tags)
            if type(note_id) is not int or note_id <= 0:
                raise ServiceError(self.anki.last_error or "Anki rejected the new note", 409)
            self.completions.submitted(save_id, note_id, expected, acknowledged=True)
            result = {"action": "created", "noteId": note_id, "audioDownloaded": audio_downloaded}
        else:
            if not existing_note_id:
                raise ServiceError("There is no existing note to update", 404)
            details = self._note_details(existing_note_id)
            existing = details["note"]
            if self.anki.last_error:
                raise VerificationError(self.anki.last_error)
            # Refresh the existing note and route all of its cards in place.
            if existing.get("modelName") != target["modelName"]:
                raise ServiceError(
                    "AnkiConnect cannot safely convert this existing note's type while preserving "
                    "its learning history. No note or card changes were made.",
                    409,
                )
            card_ids = self.completions.card_ids(details["cards"])
            if not audio_downloaded and audio_field:
                previous_audio = existing.get("fields", {}).get(audio_field, {}).get("value", "")
                if previous_audio:
                    fields.pop(audio_field, None)
                    tags = [tag for tag in tags if tag != "noAudio"]
                    remove_tags = [tag for tag in remove_tags if tag != "noAudio"]
            english_field = target["fieldMapping"].get("englishField")
            update_fields = {name: value for name, value in fields.items() if name != english_field}
            expected_fields = {
                name: value["value"] for name, value in existing.get("fields", {}).items()
            }
            expected_fields.update(update_fields)
            existing_word = self._normalize_anki_field_value(expected_fields.get(english_field, ""))
            matches_word = (
                existing_word == word
                if case_sensitive
                else self._normalize_word(existing_word) == self._normalize_word(word)
            )
            if matching_headwords:
                matches_word = any(
                    existing_word == headword["word"]
                    or (
                        not headword["caseSensitive"]
                        and self._normalize_word(existing_word)
                        == self._normalize_word(headword["word"])
                    )
                    for headword in matching_headwords
                )
            if english_field and not matches_word:
                raise ServiceError(
                    "The existing note contains a different English word; word retained", 409
                )
            expected = {
                "deckName": target["deckName"],
                "modelName": target["modelName"],
                "cardIds": card_ids,
                "englishField": english_field,
                "fields": expected_fields,
                "tags": tags,
                "removeTags": sorted(set(remove_tags) - set(tags)),
                "sourceEntry": source_entry,
            }
            if "deckId" in target:
                expected["deckId"] = target["deckId"]
            if verb_media:
                expected["verbMedia"] = verb_media
            try:
                DeckRouting.validate_target(self.anki, target)
            except RoutingError as error:
                raise ServiceError(str(error), 409) from error
            self.completions.submitted(save_id, existing_note_id, expected)
            self._validate_source_entry(source_entry)
            self._apply_existing_update(existing_note_id, expected, target)
            result = {
                "action": "updated",
                "noteId": existing_note_id,
                "audioDownloaded": audio_downloaded,
            }

        result["saveId"] = save_id
        result.update(self.completions.finish(self.anki, save_id))
        if image_selection:
            result.update(self.image_usage_result(image_selection, save_id))
        self.notes.load_db()
        if flag is not None and action == "create" and not card_id:
            self.anki.set_note_cards_flag(result["noteId"], flag)
            if self.anki.last_error:
                result["flagWarning"] = self.anki.last_error
        elif flag is not None and card_id:
            self.anki.set_card_flag(card_id, flag)
            if self.anki.last_error:
                result["flagWarning"] = self.anki.last_error

        if not audio_downloaded:
            result["audioError"] = self.diki.last_error or "Diki audio could not be downloaded"
        result.update(self._sync_after_mutation())
        return result

    def _apply_existing_update(self, note_id, expected, target):
        details = self._note_details(note_id)
        existing = details["note"]
        if existing.get("modelName") != expected["modelName"]:
            raise ServiceError(
                "AnkiConnect cannot safely convert this existing note's type while preserving "
                "its learning history. No note or card changes were made.",
                409,
            )
        card_ids = self.completions.card_ids(details["cards"])
        if card_ids != expected["cardIds"]:
            raise VerificationError(
                "The existing note's cards changed during the update; word retained"
            )
        try:
            DeckRouting.validate_target(self.anki, target)
        except RoutingError as error:
            raise ServiceError(str(error), 409) from error
        if any(card.get("deckName") != expected["deckName"] for card in details["cards"]):
            self.anki.change_deck(card_ids, expected["deckName"])
            if self.anki.last_error:
                raise ServiceError(self.anki.last_error, 503)
        update_fields = {
            name: value
            for name, value in expected["fields"].items()
            if name != expected["englishField"]
            and existing.get("fields", {}).get(name, {}).get("value") != value
        }
        if update_fields:
            self.anki.update_note_fields(note_id, update_fields)
            if self.anki.last_error:
                raise ServiceError(self.anki.last_error, 503)
        current_tags = set(existing.get("tags", []))
        for tag in sorted(set(expected["tags"]) - current_tags):
            self.anki.add_tag_to_note(note_id, tag)
            if self.anki.last_error:
                raise ServiceError(self.anki.last_error, 503)
        for tag in sorted(set(expected["removeTags"]) & current_tags):
            self.anki.remove_tag_from_note(note_id, tag)
            if self.anki.last_error:
                raise ServiceError(self.anki.last_error, 503)

    def _complete_source(self, session, result):
        try:
            result["session"] = self.sessions.complete_current(
                session["id"],
                session["current"]["id"],
                reason=result["action"],
                save_id=result.get("saveId"),
            )
            result["removedLines"] = 1
            result["cleanupPending"] = False
            self._notify_remote_preparation()
        except (OSError, UnicodeError, sqlite3.Error, SourceChanged) as error:
            result.update(
                cleanupPending=True,
                cleanupWarning=(
                    f"Note {result['noteId']} was {'updated' if result['action'] == 'updated' else 'created'} "
                    f"in Anki, but its queue entry could not be removed: {error}. "
                    "Use Retry queue removal to finish."
                ),
            )
            # Keep the existing entry/draft for retry. Do not refresh/rebind it here.
            result["session"] = {
                **session,
                "pendingRemoval": {key: value for key, value in result.items() if key != "session"},
            }
        return result

    @staticmethod
    def _source_save_result(save):
        return {
            "saveId": save["id"],
            "noteId": save["note_id"],
            "action": {"create": "created", "custom": "created custom card", "update": "updated"}[
                save["reason"]
            ],
            "verified": save["state"] == "verified",
            "confirmationWarning": save["confirmation_warning"],
            "cleanupPending": True,
        }

    @source_action
    def retry_source_removal(self, session_id: str, *, entry_id: str | None = None):
        session = self.sessions.require_current(session_id, entry_id)
        save = self.completions.completed_for_entry(session_id, session["current"]["id"])
        if not save:
            raise ServiceError("There is no completed save for this source entry", 409)
        # Local-only retry: never create, read back, flag, or sync an Anki note.
        return self._complete_source(session, self._source_save_result(save))

    @source_action
    def commit_current(
        self,
        session_id: str,
        action: str,
        remove_tags: list[str],
        flag: int | None,
        *,
        entry_id: str | None = None,
        routing_token: str | None = None,
    ):
        session = self.sessions.require_current(session_id, entry_id)
        current = session["current"]
        if not current:
            raise ServiceError("This session is complete", 409)
        if self.completions.completed_for_entry(session_id, current["id"]):
            return self.retry_source_removal(session_id, entry_id=current["id"])
        draft = session["draft"]
        if not draft:
            raise ServiceError("Load and configure the current card before saving")
        if draft.get("selectedImage") and action != "create":
            raise ServiceError("Image selection is available when creating a new note", 409)

        target = (
            self._update_target(session, draft, routing_token)
            if action == "update"
            else self._creation_target(session, draft, routing_token)
        )
        fields, _, _ = self._field_payload(session, draft)
        self._validate_schema(target, fields)
        word = self._draft_word(draft, current)
        tags = [
            tag.strip() for tag in draft.get("tags", []) if isinstance(tag, str) and tag.strip()
        ]
        existing_note_id = current.get("noteId") or draft.get("existingNoteId")
        matching_headwords = self._verified_matching_headwords(draft)

        result = self._perform_commit(
            target,
            fields,
            tags,
            remove_tags,
            action,
            existing_note_id,
            word,
            flag,
            current.get("cardId"),
            {"sessionId": session_id, "entryId": current["id"], "source": session["source"]},
            bool(draft.get("caseSensitive")),
            matching_headwords,
            draft.get("selectedImage"),
            selected_forms(self.diki, draft)[0] if target["modelName"] == VERB_MODEL else None,
        )
        return self._complete_source(session, result)

    @source_action
    def discard_current(self, session_id: str, *, entry_id: str | None = None):
        session = self.sessions.require_current(session_id, entry_id)
        result = self.sessions.complete_current(session_id, session["current"]["id"])
        self._notify_remote_preparation()
        return result

    def _notify_remote_preparation(self):
        preparation = getattr(self, "remote_preparation", None)
        if preparation is not None:
            preparation.notify()

    @source_action
    def create_custom_card(
        self,
        session_id: str,
        deck_name: str | None,
        model_name: str,
        fields: dict[str, str],
        *,
        entry_id: str | None = None,
        deck_id: int | None = None,
        routing_profile: str | None = None,
        routing_token: str | None = None,
    ):
        session = self.sessions.require_current(session_id, entry_id)
        current = session["current"]
        if not current:
            raise ServiceError("This session is complete", 409)
        if session["mode"] != "add":
            raise ServiceError("Custom cards can only be created from an add queue", 409)
        if self.completions.completed_for_entry(session_id, current["id"]):
            return self.retry_source_removal(session_id, entry_id=current["id"])

        pending_target = self._pending_target(session, "custom")
        target = pending_target or self.resolve_routing(
            session["source"],
            model_name,
            {
                "deckName": deck_name,
                "deckId": deck_id,
                "profile": routing_profile,
            },
        )
        if not pending_target:
            DeckRouting.check_token(target, routing_token)
        deck_name = target["deckName"]

        schema = self.anki.model_schema(model_name)
        if schema is None:
            raise ServiceError(self.anki.last_error or "Anki note type could not be read", 503)
        unknown_fields = set(fields) - set(schema["fields"])
        if unknown_fields:
            raise ServiceError(
                f"Fields are not in model {model_name}: {', '.join(sorted(unknown_fields))}"
            )
        note_fields = {field: str(fields.get(field, "")) for field in schema["fields"]}
        queue_word = current.get("word") or (session["draft"] or {}).get("word")
        if not isinstance(queue_word, str) or not queue_word.strip():
            raise ServiceError("The queue word is missing")
        expected = {
            "deckName": deck_name,
            "modelName": model_name,
            "fields": note_fields,
            "sourceEntry": {
                "sessionId": session_id,
                "entryId": current["id"],
                "source": session["source"],
            },
        }
        if "deckId" in target:
            expected["deckId"] = target["deckId"]
        try:
            with self.completions.lock():
                profile = self.completions.profile(self.anki)
                save, resumed = self.completions.prepare(
                    profile,
                    queue_word,
                    {
                        **expected,
                        "target": target,
                        "sourceEntry": {
                            "sessionId": session_id,
                            "entryId": current["id"],
                            "source": session["source"],
                        },
                    },
                    "custom",
                    expected={"mediaPreparing": True},
                )
                if (
                    resumed
                    and not save["note_id"]
                    and json.loads(save["expected_json"]).get("mediaPreparing")
                ):
                    resumed = False
                if resumed:
                    self.completions.recover(self.anki, save)
                    note_id = self.completions.get(save["id"])["note_id"]
                else:
                    self.sessions.require_current(session_id, current["id"])
                    try:
                        DeckRouting.validate_target(self.anki, target)
                    except RoutingError:
                        self.completions.expect(save["id"], {"mediaPreparing": True})
                        raise
                    self.completions.expect(save["id"], expected)
                    note_id = self.anki.add_note(deck_name, model_name, note_fields)
                    if type(note_id) is not int or note_id <= 0:
                        raise ServiceError(
                            self.anki.last_error or "Anki rejected the custom note", 409
                        )
                    self.completions.submitted(save["id"], note_id, expected, acknowledged=True)
                result = {"action": "created custom card", "noteId": note_id, "saveId": save["id"]}
                result.update(self.completions.finish(self.anki, save["id"]))
                self.notes.load_db()
        except (VerificationError, OSError, sqlite3.Error) as error:
            raise ServiceError(f"Save not confirmed; word retained. {error}", 503) from error
        result = self._complete_source(session, result)
        result.update(self._sync_after_mutation())
        return result

    def status(self):
        self._ensure_sync_state()
        return {
            "ankiAvailable": self.anki.is_available(),
            "ankiError": self.anki.last_error,
            "geminiConfigured": bool(self.gemini.client),
            "databasePath": str(self.notes.db_path),
            "syncPending": self._sync_dirty,
            "syncError": self._sync_error,
        }

    def decks(self):
        decks = self.anki.deck_names()
        if self.anki.last_error:
            raise ServiceError(self.anki.last_error, 503)
        return decks

    def deck_context(self, deck_name: str):
        model_counts = self.anki.deck_model_counts(deck_name)
        if self.anki.last_error:
            raise ServiceError(self.anki.last_error, 503)
        return {
            "deckName": deck_name,
            "models": [item["name"] for item in model_counts],
            "modelCounts": model_counts,
        }

    def deck_tree(self):
        deck_names = self.anki.deck_names()
        if self.anki.last_error:
            raise ServiceError(self.anki.last_error, 503)

        roots: list[dict[str, Any]] = []
        children_by_path: dict[str, list[dict[str, Any]]] = {"": roots}
        for deck_name in sorted(deck_names):
            path = ""
            for part in deck_name.split("::"):
                path = f"{path}::{part}" if path else part
                if path not in children_by_path:
                    node = {"name": part, "fullName": path, "children": []}
                    children_by_path.setdefault(
                        path.rsplit("::", 1)[0] if "::" in path else "", []
                    ).append(node)
                    children_by_path[path] = node["children"]
        return roots

    def models(self):
        models = self.anki.model_names()
        if self.anki.last_error:
            raise ServiceError(self.anki.last_error, 503)
        return models

    def model_schema(self, model_name: str):
        schema = self.anki.model_schema(model_name)
        if schema is None:
            raise ServiceError(self.anki.last_error or "Unable to load the note type", 503)
        return schema

    def gemini_translation(self, word: str, diki_translations: list[list[str]]):
        return {"text": self.gemini.get_word_translation(word, diki_translations)}

    def gemini_review(
        self, word: str, current_translation: str, proposed_translations: list[list[str]]
    ):
        proposed = "; ".join(", ".join(group) for group in proposed_translations if group)
        question = (
            "Dla angielskiego slowa ponizej porownaj polskie tlumaczenia. "
            "Krotko wyjasnij, ktore sa najlepsze i czy cos jest bledne. "
            f"Slowo: {word}\nObecna fiszka: {current_translation}\nPropozycje: {proposed}"
        )
        return {"text": self.gemini.get_answer(question)}

    @staticmethod
    def _deck_query(deck_name: str | None) -> str:
        return f'deck:"{deck_name}"' if deck_name else ""

    def review_inventory(self, deck_name: str | None):
        query = self._deck_query(deck_name)
        card_ids = self.anki.invoke("findCards", query=query) or []
        cards = self.anki.cards_info(card_ids)
        note_ids = sorted({card.get("note") for card in cards if card.get("note")})
        notes = self.anki.notes_info(note_ids)
        tags = Counter(tag for note in notes for tag in note.get("tags", []))
        flags = []
        for flag in range(1, 8):
            flag_query = f"{query} flag:{flag}".strip()
            count = len(self.anki.invoke("findCards", query=flag_query) or [])
            if count:
                flags.append({"value": flag, "count": count})
        if self.anki.last_error:
            raise ServiceError(self.anki.last_error, 503)
        return {
            "tags": [{"value": tag, "count": count} for tag, count in sorted(tags.items())],
            "flags": flags,
        }

    def review_snapshot(self, kind: str, value: str | int, deck_name: str | None):
        """A one-off, unsaved list of notes/cards matching a tag or flag filter.

        Unlike an add queue, this is never persisted: it's a live snapshot of
        current Anki state, walked entirely in the browser.
        """
        query = self._deck_query(deck_name)
        if kind == "tag":
            tag = str(value)
            query = f'{query} tag:"{tag}"'.strip()
            note_ids = self.anki.invoke("findNotes", query=query) or []
            items = [{"noteId": note_id, "cardId": None} for note_id in note_ids]
        else:
            flag = int(value)
            query = f"{query} flag:{flag}".strip()
            card_ids = self.anki.invoke("findCards", query=query) or []
            cards = self.anki.cards_info(card_ids)
            items = [
                {"noteId": card.get("note"), "cardId": card.get("cardId")}
                for card in cards
                if card.get("note") and card.get("cardId")
            ]
        if self.anki.last_error:
            raise ServiceError(self.anki.last_error, 503)
        if not items:
            raise ServiceError("No Anki cards matched this review filter", 404)
        return {"items": items, "filter": {"kind": kind, "value": value, "deckName": deck_name}}

    def review_item_lookup(
        self, word: str, field_mapping: dict[str, Any], *, headword: str | None = None
    ):
        query = " ".join(word.split())
        pseudo_session = {"fieldMapping": field_mapping}
        try:
            result = (
                self.diki.lookup(query, headword=headword)
                if headword is not None
                else self.diki.lookup(query)
            )
        except ResourceError as error:
            raise ServiceError(str(error), 503) from error
        existing_note_id = (
            self._find_existing_note_id(
                result.word,
                pseudo_session,
                case_sensitive=result.case_sensitive,
                matching_headwords=result.matching_headwords,
            )
            if result.word
            else None
        )
        return {
            "word": result.word or query,
            "resolvedWord": result.word,
            "caseSensitive": result.case_sensitive,
            "exactMatch": bool(result.meanings),
            "groups": self._translation_groups(result.translations, result.meanings),
            "verbFormsVersion": 1,
            "suggestions": result.suggestions,
            **self._lookup_classification(result, query),
            "existingNoteId": existing_note_id,
            "existingModelName": self._existing_verb_model(existing_note_id, result.meanings),
        }

    def review_item_existing_note(
        self, note_id: int, draft: dict[str, Any] | None, field_mapping: dict[str, Any] | None
    ):
        details = self._note_details(note_id)
        note = details["note"]
        fields = {
            name: self._preview_existing_field(
                name, value["value"], {"fieldMapping": {"imageField": "image"}}
            )
            for name, value in note.get("fields", {}).items()
        }
        response = {
            "noteId": note_id,
            "modelName": note.get("modelName"),
            "fields": fields,
            "tags": note.get("tags", []),
            "cards": details["cards"],
        }
        if draft and field_mapping:
            pseudo_session = {
                "deckName": None,
                "modelName": None,
                "fieldMapping": field_mapping,
                "current": {},
            }
            try:
                target = self._card_target(pseudo_session, draft)
                proposed, _, _ = self._field_payload(pseudo_session, draft)
                proposed = self._merge_existing_preview_fields(proposed, target, note_id)
                response["proposedFields"] = proposed
                response["fieldDiff"] = [
                    {
                        "field": name,
                        "existing": fields.get(name, ""),
                        "proposed": value,
                        "changed": fields.get(name, "") != value,
                    }
                    for name, value in proposed.items()
                ]
            except ServiceError:
                pass
        return response

    def review_item_preview(
        self,
        draft: dict[str, Any],
        deck_name: str | None,
        model_name: str | None,
        field_mapping: dict[str, Any],
    ):
        pseudo_session = {
            "deckName": deck_name,
            "modelName": model_name,
            "fieldMapping": field_mapping,
            "current": {},
        }
        fields, translation_html, selected_groups = self._field_payload(pseudo_session, draft)
        target = (
            self._update_target(pseudo_session, draft)
            if draft.get("existingNoteId")
            else self._creation_target(pseudo_session, draft)
        )
        word = self._draft_word(draft, pseudo_session["current"])
        if draft.get("existingNoteId"):
            fields = self._merge_existing_preview_fields(fields, target, draft["existingNoteId"])
        return {
            "word": word,
            "translationHtml": translation_html,
            "selectedGroups": selected_groups,
            "fields": fields,
            "verbFormsIssues": selected_forms(self.diki, draft)[1],
            "tags": draft.get("tags", []),
            "audioFile": self._audio_filename(word),
            "target": target,
        }

    def review_item_commit(
        self,
        note_id: int | None,
        card_id: int | None,
        draft: dict[str, Any],
        action: str,
        remove_tags: list[str],
        flag: int | None,
        deck_name: str | None,
        model_name: str | None,
        field_mapping: dict[str, Any],
        routing_token: str | None = None,
    ):
        pseudo_session = {
            "deckName": deck_name,
            "modelName": model_name,
            "fieldMapping": field_mapping,
            "current": {},
        }
        target = (
            self._update_target(pseudo_session, draft, routing_token)
            if action == "update"
            else self._creation_target(pseudo_session, draft)
        )
        fields, _, _ = self._field_payload(pseudo_session, draft)
        self._validate_schema(target, fields)
        word = self._draft_word(draft, pseudo_session["current"])
        tags = [
            tag.strip() for tag in draft.get("tags", []) if isinstance(tag, str) and tag.strip()
        ]
        existing_note_id = note_id or draft.get("existingNoteId")
        return self._perform_commit(
            target,
            fields,
            tags,
            remove_tags,
            action,
            existing_note_id,
            word,
            flag,
            card_id,
            case_sensitive=bool(draft.get("caseSensitive")),
            matching_headwords=self._verified_matching_headwords(draft),
            verb_forms=selected_forms(self.diki, draft)[0]
            if target["modelName"] == VERB_MODEL
            else None,
        )
