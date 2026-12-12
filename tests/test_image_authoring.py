import base64
import hashlib
import importlib
import io
import sqlite3
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup
from fastapi.testclient import TestClient
from PIL import Image

from backend.services import FactoryService, ServiceError
from backend.word_completion import VerificationError, WordCompletion
from external_apis.diki_api import resolve_lookup
from external_apis.diki_images import vocabulary_image_url
from external_apis.diki_resources import CacheMiss, DikiResources
from external_apis.image_resources import (
    IMAGE_MAPPING,
    IMAGE_MODEL,
    ImageResources,
    normalize_image,
)
from external_apis.image_sources import ImageError
from tests.completion_helpers import ReadBackAnki, install_completion, install_source
from tests.test_diki_resources import response
from tests.test_target_selection import FakeIndex, FakeNoAudioDiki


def picture(size=(1200, 600), mode="RGB", *, orientation=None):
    image = Image.new(mode, size, (40, 120, 180, 100) if mode == "RGBA" else (40, 120, 180))
    output = io.BytesIO()
    if orientation:
        exif = Image.Exif()
        exif[274] = orientation
        image.save(output, format="JPEG", exif=exif)
    else:
        image.save(output, format="PNG" if mode == "RGBA" else "JPEG")
    return output.getvalue()


class ImageAnki(ReadBackAnki):
    last_error = None

    def __init__(self):
        self.media = {}
        self.stored = []
        self.fail_store = False
        self.unavailable_readback = False
        self.calls = 0

    def model_schema(self, model_name):
        return {
            "name": model_name,
            "fields": ["en_word", "pl_translation", "audio_en", "image", "sentences"],
        }

    def store_media_file(self, filename, content):
        self.last_error = None
        if self.fail_store:
            self.last_error = "Image upload failed"
            return None
        actual = "returned-image.jpg"
        self.media[actual] = content
        self.stored.append(filename)
        return actual

    def invoke(self, action, **params):
        self.last_error = None
        if action == "retrieveMediaFile":
            if self.unavailable_readback:
                self.last_error = "Media request unavailable"
                return None
            return base64.b64encode(self.media.get(params["filename"], b"")).decode()
        return super().invoke(action, **params)

    def add_note(self, deck, model, fields, tags):
        self.call = (deck, model, dict(fields), list(tags))
        self.calls += 1
        return 99

    def sync(self):
        return True


class ImageAuthoringTests(unittest.TestCase):
    def resources(self, *, download=None):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        sources = Mock()
        sources.download.side_effect = download or (lambda *_args: picture())
        resources = ImageResources(
            root=Path(directory.name), sources=sources, diki_get=lambda _url: picture()
        )
        self.addCleanup(resources.close)
        return resources, sources

    def candidate(self, resources, word="streamline"):
        return resources.register(
            word,
            word,
            {
                "provider": "pixabay",
                "providerId": "one",
                "title": "image",
                "downloadUrl": "https://cdn.pixabay.com/image.jpg",
                "previewUrl": "https://cdn.pixabay.com/image.jpg",
                "sourceUrl": "https://pixabay.com/photos/example/",
                "creator": "Author",
                "creatorUrl": "https://pixabay.com/photos/example/",
            },
        )

    def service(self):
        service: Any = FactoryService.__new__(FactoryService)
        install_completion(self, service)
        service.anki = ImageAnki()
        service.notes = FakeIndex()
        service.diki = FakeNoAudioDiki()
        service.images, sources = self.resources()
        session = install_source(service)
        service.sessions.update_session(
            session["id"],
            deck_name="English",
            model_name="Basic [reverse+audio]",
            field_mapping={
                "englishField": "en_word",
                "translationField": "pl_translation",
                "audioField": "audio_en",
            },
        )
        draft = {
            "entryId": session["current"]["id"],
            "word": "streamline",
            "resolvedWord": "streamline",
            "lookupQuery": "streamline",
            "groups": [[{"value": "usprawniać", "selected": True}]],
            "tags": [],
            "dikiImages": [],
        }
        service.sessions.replace_current_draft(session["id"], draft, session["current"]["id"])
        return service, session, sources

    def test_cached_html_gallery_is_scoped_to_the_resolved_entry(self):
        content = (Path(__file__).parent / "diki_cases" / "image-entries.html").read_text()
        result = resolve_lookup(content, "trunk")
        self.assertEqual(
            result.images,
            [
                "https://www.diki.pl/images-common/words/tree_trunk.jpg",
                "https://www.diki.pl/images-common/words/trunk_box.jpg",
            ],
        )
        self.assertEqual(
            resolve_lookup(content, "boot").images,
            ["https://www.diki.pl/images-common/words/car_trunk.jpg"],
        )
        self.assertEqual(resolve_lookup(content, "unknown").images, [])
        self.assertEqual(result.translations, [["pień (rosnącego drzewa)"], ["kufer", "skrzynia"]])
        self.assertEqual(
            result.image_bundles,
            [
                {
                    "translations": ["pień (rosnącego drzewa)", "kufer", "skrzynia"],
                    "urls": result.images,
                }
            ],
        )
        two_trunk_bundles = resolve_lookup(
            content.replace('class="hw">boot<', 'class="hw">trunk<'), "trunk"
        )
        self.assertEqual(
            two_trunk_bundles.image_bundles,
            [
                *result.image_bundles,
                {
                    "translations": ["bagażnik"],
                    "urls": ["https://www.diki.pl/images-common/words/car_trunk.jpg"],
                },
            ],
        )

    def test_diki_picker_and_save_require_a_match_to_current_polish_translations(self):
        service, session, _ = self.service()
        session_id, entry_id = session["id"], session["current"]["id"]
        first_url = "https://www.diki.pl/images-common/words/first.jpg"
        second_url = "https://www.diki.pl/images-common/words/second.jpg"
        first = service.images.register_diki("streamline", first_url)
        second = service.images.register_diki("streamline", second_url)
        service.images.ensure(first, "streamline")
        service.images.ensure(second, "streamline")
        draft = service.sessions.get_session(session_id)["draft"]
        draft["dikiImages"] = [first_url, second_url]
        draft["dikiImageBundles"] = [
            {"translations": ["usprawniać"], "urls": [first_url]},
            {"translations": ["usprawniać", "upraszczać"], "urls": []},
            {"translations": ["opływowy"], "urls": [second_url]},
        ]
        service.sessions.replace_current_draft(session_id, draft, entry_id)
        self.assertEqual(
            [
                candidate["id"]
                for candidate in service.current_images(session_id, entry_id)["candidates"]
            ],
            [first],
        )
        with self.assertRaisesRegex(ServiceError, "does not match"):
            service.select_image(session_id, entry_id, second)
        service.select_image(session_id, entry_id, first)

        updated = service.sessions.get_session(session_id)["draft"]
        updated["groups"] = [[{"value": "opływowy", "selected": True}]]
        updated["dikiImageBundles"] = [{"translations": ["opływowy"], "urls": [first_url]}]
        service.update_current_draft(session_id, updated, entry_id=entry_id)
        self.assertEqual(
            [
                candidate["id"]
                for candidate in service.current_images(session_id, entry_id)["candidates"]
            ],
            [second],
        )
        with self.assertRaisesRegex(ServiceError, "does not match"):
            service.commit_current(session_id, "create", [], None, entry_id=entry_id)
        self.assertEqual(service.anki.stored, [])
        self.assertEqual(service.anki.calls, 0)

        service.select_image(session_id, entry_id, second)
        result = service.commit_current(session_id, "create", [], None, entry_id=entry_id)
        self.assertTrue(result["verified"])
        self.assertIn('src="returned-image.jpg"', service.anki.call[2]["image"])

    def test_image_url_rejects_other_hosts_details_thumbnails_and_traversal(self):
        for url in (
            "https://evil.example/a.jpg",
            "//evil.example/a.jpg",
            "/dictionary/picture/meaning/4279",
            "/images-common/words/../secret.jpg",
            "/images-common/words/%2fsecret.jpg",
            "/images-common/words/image.jpg?redirect=elsewhere",
            "http://www.diki.pl/images-common/words/a.jpg",
        ):
            self.assertIsNone(vocabulary_image_url(url))
        self.assertEqual(
            vocabulary_image_url("/images-common/words/a.jpg"),
            "https://www.diki.pl/images-common/words/a.jpg",
        )

    def test_diki_image_transport_honours_offline_mode_and_does_not_scan_jpeg_metadata_as_html(
        self,
    ):
        with tempfile.TemporaryDirectory() as temporary:
            get = Mock(return_value=response(picture() + b"captcha checking your browser"))
            with DikiResources(Path(temporary), offline=True, get=get) as resources:
                with self.assertRaises(CacheMiss):
                    resources.fetch_image("https://www.diki.pl/images-common/words/trunk.jpg")
                get.assert_not_called()
                resources.offline = False
                content = resources.fetch_image("https://www.diki.pl/images-common/words/trunk.jpg")
                self.assertTrue(content.startswith(b"\xff\xd8\xff"))
                self.assertFalse(resources.setting("cooldown_until", 0))

    def test_resize_applies_orientation_bounds_and_preserves_small_images_and_alpha(self):
        output, extension, width, height = normalize_image(picture(orientation=6))
        self.assertEqual((extension, width, height), ("jpg", 400, 800))
        with Image.open(io.BytesIO(output)) as image:
            self.assertFalse(image.getexif())
        self.assertEqual(normalize_image(picture((128, 64)))[2:], (128, 64))
        output, extension, width, height = normalize_image(picture((1000, 1000), "RGBA"))
        self.assertEqual((extension, width, height), ("png", 800, 800))
        with Image.open(io.BytesIO(output)) as image:
            self.assertEqual(image.mode, "RGBA")
        with self.assertRaises(ImageError):
            normalize_image(b"<html>challenge</html>")

    def test_asset_is_reused_and_other_words_or_forged_asset_ids_cannot_select_it(self):
        resources, sources = self.resources()
        identifier = self.candidate(resources)
        first = resources.ensure(identifier, "streamline")
        self.assertEqual(resources.ensure(identifier, "streamline")["assetId"], first["assetId"])
        sources.download.assert_called_once()
        self.assertEqual((first["width"], first["height"]), (800, 400))
        with self.assertRaises(ImageError):
            resources.ensure(identifier, "different word")
        with self.assertRaises(ImageError):
            resources.selected({"id": identifier, "assetId": "forged"}, "streamline")
        with self.assertRaises(ImageError):
            resources.ensure("../../escape", "streamline")
        with self.assertRaises(ImageError):
            resources.asset_path("../../escape.jpg")

    def test_selection_then_clear_keeps_normal_target_and_does_not_mutate_anki(self):
        service, session, _ = self.service()
        identifier = self.candidate(service.images)
        selected = service.select_image(session["id"], session["current"]["id"], identifier)
        draft = service.sessions.get_session(session["id"])["draft"]
        self.assertEqual(
            service._card_target(service.sessions.get_session(session["id"]), draft)["modelName"],
            IMAGE_MODEL,
        )
        self.assertEqual(selected["selectedImage"]["id"], identifier)
        # Ordinary autosave is not an image-selection authority.
        service.update_current_draft(
            session["id"], {**draft, "selectedImage": None}, entry_id=session["current"]["id"]
        )
        self.assertIsNotNone(service.sessions.get_session(session["id"])["draft"]["selectedImage"])
        service.select_image(session["id"], session["current"]["id"], None)
        current = service.sessions.get_session(session["id"])
        self.assertEqual(
            service._card_target(current, current["draft"])["modelName"], "Basic [reverse+audio]"
        )
        self.assertEqual(service.anki.stored, [])
        self.assertEqual(service.anki.calls, 0)

    def test_gallery_keeps_image_order_and_centers_the_last_image_in_an_odd_row(self):
        resources, _ = self.resources()
        identifier = self.candidate(resources)
        candidate = resources.ensure(identifier, "streamline")
        selection = {"id": identifier, "assetId": candidate["assetId"]}
        for count in range(1, 5):
            with self.subTest(count=count):
                filenames = [f"image-{index}.jpg" for index in range(count)]
                gallery = resources.media_gallery_html(
                    [(selection, "streamline", filename) for filename in filenames]
                )
                parsed = BeautifulSoup(gallery, "html.parser")
                cells = parsed.select(".af-image-gallery > div")
                self.assertEqual(
                    [image["src"] for image in parsed.select(".af-image-gallery > div > img")],
                    filenames,
                )
                self.assertEqual(
                    ["grid-column:1 / -1;" in cell["style"] for cell in cells],
                    [False] * (count - 1) + [bool(count % 2)],
                )

    def test_selected_image_is_stored_once_using_returned_filename_and_verified(self):
        service, session, _ = self.service()
        identifier = self.candidate(service.images)
        service.select_image(session["id"], session["current"]["id"], identifier)
        result = service.commit_current(
            session["id"], "create", [], None, entry_id=session["current"]["id"]
        )
        self.assertTrue(result["verified"])
        self.assertEqual(service.anki.call[1], IMAGE_MODEL)
        self.assertIn('src="returned-image.jpg"', service.anki.call[2]["image"])
        self.assertIn('class="af-image-gallery"', service.anki.call[2]["image"])
        self.assertEqual(len(service.anki.stored), 1)
        self.assertEqual(result["session"]["current"]["word"], "take")
        self.assertEqual(
            service.sessions.get_session(session["id"])["modelName"], "Basic [reverse+audio]"
        )

    def test_image_upload_failure_retains_word_and_can_retry_before_addnote(self):
        service, session, _ = self.service()
        identifier = self.candidate(service.images)
        service.select_image(session["id"], session["current"]["id"], identifier)
        service.anki.fail_store = True
        with self.assertRaises(ServiceError):
            service.commit_current(
                session["id"], "create", [], None, entry_id=session["current"]["id"]
            )
        self.assertEqual(service.anki.calls, 0)
        self.assertEqual(
            service.sessions.get_session(session["id"])["current"]["word"], "streamline"
        )
        service.anki.fail_store = False
        result = service.commit_current(
            session["id"], "create", [], None, entry_id=session["current"]["id"]
        )
        self.assertTrue(result["verified"])
        self.assertEqual(service.anki.calls, 1)

    def test_unavailable_media_readback_preserves_acknowledged_creation_semantics(self):
        service, session, _ = self.service()
        identifier = self.candidate(service.images)
        service.select_image(session["id"], session["current"]["id"], identifier)
        service.anki.unavailable_readback = True
        result = service.commit_current(
            session["id"], "create", [], None, entry_id=session["current"]["id"]
        )
        self.assertFalse(result["verified"])
        self.assertIn("retrieveMediaFile", result["confirmationWarning"])
        self.assertEqual(service.anki.calls, 1)
        self.assertEqual(result["session"]["current"]["word"], "take")

    def test_usage_queue_failure_does_not_relabel_a_verified_note_as_unsaved(self):
        service, session, _ = self.service()
        identifier = self.candidate(service.images)
        service.select_image(session["id"], session["current"]["id"], identifier)
        service.images.record_use = Mock(
            side_effect=sqlite3.OperationalError("fixture storage failure")
        )
        result = service.commit_current(
            session["id"], "create", [], None, entry_id=session["current"]["id"]
        )
        self.assertTrue(result["verified"])
        self.assertIn("could not be queued", result["imageWarning"])
        self.assertEqual(result["session"]["current"]["word"], "take")
        self.assertEqual(service.anki.calls, 1)

    def test_wrong_image_bytes_fail_verification(self):
        anki = ImageAnki()
        anki.call = ("English", IMAGE_MODEL, {"en_word": "word"}, [])
        anki.media["image.jpg"] = b"wrong"
        with self.assertRaisesRegex(VerificationError, "image differs"):
            WordCompletion.compare(
                anki,
                99,
                {
                    "modelName": IMAGE_MODEL,
                    "fields": {"en_word": "word"},
                    "imageMedia": {
                        "filename": "image.jpg",
                        "digest": hashlib.sha256(b"correct").hexdigest(),
                    },
                },
            )

    def test_search_and_select_reject_stale_entry_after_download(self):
        service, session, sources = self.service()
        identifier = self.candidate(service.images)

        def download(*_args):
            service.sessions.complete_current(session["id"], session["current"]["id"])
            return picture()

        sources.download.side_effect = download
        with self.assertRaises(ServiceError):
            service.select_image(session["id"], session["current"]["id"], identifier)
        self.assertFalse(service.sessions.get_session(session["id"])["draft"].get("selectedImage"))
        self.assertEqual(service.anki.stored, [])

    def test_existing_note_image_conversion_is_rejected(self):
        with self.assertRaises(ServiceError):
            FactoryService._card_target(
                {"deckName": "English", "modelName": "Basic", "fieldMapping": {}},
                {"existingNoteId": 12, "selectedImage": {"id": "anything"}},
            )
        self.assertEqual(IMAGE_MAPPING["imageField"], "image")

    def test_existing_anki_image_media_is_served_to_preview(self):
        service, _, _ = self.service()
        original = picture()
        service.anki.media["retained.jpg"] = original
        module = importlib.import_module("backend.app")
        with patch.object(module, "service", service):
            client = TestClient(module.app)
            response = client.get("/backend/anki/media", params={"filename": "retained.jpg"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["content-type"], "image/jpeg")
            self.assertEqual(response.content, original)
            self.assertEqual(
                client.get(
                    "/backend/anki/media", params={"filename": "../../evil.html"}
                ).status_code,
                400,
            )

    def test_http_routes_bind_selection_to_entry_and_serve_verified_local_pixels(self):
        service, session, _ = self.service()
        identifier = self.candidate(service.images)
        module = importlib.import_module("backend.app")
        with patch.object(module, "service", service):
            client = TestClient(module.app)
            base = f"/backend/sessions/{session['id']}/current/images"
            entry = {"entryId": session["current"]["id"]}
            self.assertEqual(client.post(base, json=entry).json()["candidates"], [])
            self.assertEqual(
                client.post(base + "/search", json={**entry, "provider": "openverse"}).status_code,
                422,
            )
            stale = client.post(
                base + "/select", json={"entryId": "stale", "candidateId": identifier}
            )
            self.assertEqual(stale.status_code, 409)
            chosen = client.post(base + "/select", json={**entry, "candidateId": identifier})
            self.assertEqual(chosen.status_code, 200)
            preview = client.get(chosen.json()["selectedImage"]["previewUrl"])
            self.assertEqual(preview.status_code, 200)
            self.assertEqual(preview.headers["content-type"], "image/jpeg")
            self.assertTrue(preview.content.startswith(b"\xff\xd8\xff"))
            self.assertEqual(client.get("/backend/images/assets/not-an-asset.jpg").status_code, 400)
            self.assertEqual(
                client.post(base + "/select", json={**entry, "candidateId": None}).status_code, 200
            )
            self.assertEqual(service.anki.stored, [])
