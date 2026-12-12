"""Optional image actions bound to the current source entry and resolved headword."""

import json
import sqlite3
import threading
from abc import ABC, abstractmethod
from typing import Any

from backend.storage import SessionStore, SourceChanged
from external_apis.diki_api import DikiApi
from external_apis.image_resources import ImageResources
from external_apis.image_sources import ImageError


class ImageWorkflow(ABC):
    sessions: SessionStore
    diki: DikiApi
    images: ImageResources | None

    @staticmethod
    @abstractmethod
    def _draft_word(draft: dict[str, Any], current: dict[str, Any]) -> str: ...

    @staticmethod
    @abstractmethod
    def _selected_translation_groups(draft: dict[str, Any]) -> list[list[str]]: ...

    @staticmethod
    def _eligible_diki_urls(draft: dict, meanings: list[list[str]]) -> list[str]:
        selected = {value for group in meanings for value in group if value != "<br>"}
        return list(
            dict.fromkeys(
                url
                for bundle in draft.get("dikiImageBundles") or []
                if selected.intersection(bundle["translations"])
                for url in bundle["urls"]
            )
        )

    def _check_diki_image(self, candidate_id: str, word: str, eligible_urls: list[str]) -> bool:
        from backend.services import ServiceError

        metadata = self.image_resources().candidate(candidate_id, word)["metadata"]
        is_diki = metadata["provider"] == "diki"
        if is_diki and metadata["providerId"] not in eligible_urls:
            raise ServiceError(
                "The selected Diki image does not match the current Polish translations. "
                "Remove it or choose a matching image.",
                409,
            )
        return is_diki

    def image_resources(self) -> ImageResources:
        if getattr(self, "images", None) is None:
            if not hasattr(self, "_image_lock"):
                self._image_lock = threading.Lock()
            with self._image_lock:
                if getattr(self, "images", None) is None:
                    self.images = ImageResources(diki_get=self.diki.resources.fetch_image)
        images = self.images
        assert images is not None
        return images

    def image_usage_result(self, selection: dict, save_id: str) -> dict[str, str]:
        try:
            self.image_resources().record_use(selection["id"], save_id)
        except (ImageError, OSError, sqlite3.Error):
            return {
                "imageWarning": "The note was saved, but the image-source usage event could not be queued."
            }
        return {}

    def _image_context(self, session_id: str, entry_id: str) -> dict:
        from backend.services import ServiceError

        try:
            with self.sessions.lock():
                session = self.sessions.require_current(session_id, entry_id)
                draft = session.get("draft") or {}
                if (
                    session["mode"] != "add"
                    or not draft.get("resolvedWord")
                    or draft.get("existingNoteId")
                    or (session.get("current") or {}).get("noteId")
                ):
                    raise ServiceError(
                        "Image selection is available for newly created Diki words", 409
                    )
                word = self._draft_word(draft, session["current"])
                urls = draft.get("dikiImages") or []
                meanings = [
                    [value for value in group if value != "<br>"]
                    for group in self._selected_translation_groups(draft)
                ]
                return {
                    "word": word,
                    "urls": self._eligible_diki_urls(draft, meanings),
                    "selectedImage": draft.get("selectedImage"),
                    "meanings": [group for group in meanings if group],
                    "identity": json.dumps(
                        [word, draft.get("lookupQuery"), urls, draft.get("dikiImageBundles")],
                        ensure_ascii=False,
                    ),
                }
        except (SourceChanged, KeyError) as error:
            raise ServiceError("The current word changed; reload its image picker", 409) from error

    def _check_image_context(
        self, session_id: str, entry_id: str, context: dict, *, meanings=False
    ):
        from backend.services import ServiceError

        current = self._image_context(session_id, entry_id)
        if current["identity"] != context["identity"] or (
            meanings and current["meanings"] != context["meanings"]
        ):
            raise ServiceError(
                "The word or selected meanings changed; reopen the image search", 409
            )
        return current

    def current_images(self, session_id: str, entry_id: str, *, retry: bool = False):
        context = self._image_context(session_id, entry_id)
        candidates = self.image_resources().diki_candidates(
            context["word"], context["urls"], retry=retry
        )
        self._check_image_context(session_id, entry_id, context, meanings=True)
        return {"candidates": candidates, "selectedImage": context["selectedImage"]}

    def search_images(self, session_id: str, entry_id: str, provider: str, query_id: str | None):
        context = self._image_context(session_id, entry_id)
        result = self.image_resources().search(
            context["word"], provider, query_id=query_id, meanings=context["meanings"]
        )
        self._check_image_context(session_id, entry_id, context, meanings=bool(query_id))
        return result

    def image_query(self, session_id: str, entry_id: str):
        context = self._image_context(session_id, entry_id)
        result = self.image_resources().prepare_query(context["word"], context["meanings"])
        self._check_image_context(session_id, entry_id, context, meanings=True)
        return result

    def select_image(self, session_id: str, entry_id: str, candidate_id: str | None):
        context = self._image_context(session_id, entry_id)
        is_diki = bool(
            candidate_id and self._check_diki_image(candidate_id, context["word"], context["urls"])
        )
        selected = (
            self.image_resources().ensure(candidate_id, context["word"]) if candidate_id else None
        )
        with self.sessions.lock():
            self._check_image_context(session_id, entry_id, context, meanings=is_diki)
            session = self.sessions.require_current(session_id, entry_id)
            draft = {**session["draft"], "selectedImage": selected}
            self.sessions.replace_current_draft(session_id, draft, entry_id)
        return {"selectedImage": selected}
