import base64
import hashlib
import io
import json
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from external_apis.anki_connect import AnkiConnect
from external_apis.image_llama import prepare_image_query
from external_apis.image_quota import RequestBudget
from external_apis.image_sources import ImageError, ImageSources
from tests import test_image_authoring as fixtures
from tests.test_image_authoring import picture


class ImageSourcesTests(unittest.TestCase):
    def test_media_error_diagnostics_do_not_dump_encoded_image_bytes(self):
        response = Mock()
        response.json.return_value = {"error": "not stored", "result": None}
        content = b"private test image bytes"
        output = io.StringIO()
        with (
            patch("external_apis.anki_connect.requests.post", return_value=response),
            redirect_stdout(output),
        ):
            self.assertIsNone(AnkiConnect().store_media_file("image.jpg", content))
        self.assertIn("image.jpg", output.getvalue())
        self.assertNotIn(base64.b64encode(content).decode(), output.getvalue())

    def test_each_provider_uses_one_five_result_request_and_cache_avoids_repeats(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            session = Mock()
            unsplash = {
                "id": "photo",
                "urls": {"small": "https://images.unsplash.com/photo?ixid=tracking&w=400"},
                "links": {
                    "html": "https://unsplash.com/photos/photo",
                    "download_location": "https://api.unsplash.com/photos/photo/download?ixid=tracking",
                },
                "user": {"name": "Author", "links": {"html": "https://unsplash.com/@author"}},
            }
            pixabay = {
                "id": 1,
                "webformatURL": "https://cdn.pixabay.com/photo.jpg",
                "pageURL": "https://pixabay.com/photos/example/",
                "user": "Author",
            }
            first, second = Mock(status_code=200, headers={}), Mock(status_code=200, headers={})
            first.json.return_value = {"results": [unsplash] * 5}
            second.json.return_value = {"hits": [pixabay] * 5}
            session.get.side_effect = [first, second]
            client = ImageSources(root, quota_root=root, session=session)
            with patch.dict(
                "os.environ",
                {"UNSPLASH_ACCESS_KEY": "test-unsplash", "PIXABAY_API_KEY": "test-pixabay"},
            ):
                images = client.search("unsplash", "hammock")
                self.assertEqual(len(images["images"]), 5)
                self.assertIn("w=800", images["images"][0]["downloadUrl"])
                self.assertIn("ixid=tracking", images["images"][0]["downloadUrl"])
                self.assertTrue(client.search("unsplash", "hammock")["cached"])
                self.assertEqual(len(client.search("pixabay", "hammock")["images"]), 5)
            self.assertEqual(session.get.call_count, 2)
            for call in session.get.call_args_list:
                self.assertEqual(call.kwargs["params"]["per_page"], 5)
                self.assertFalse(call.kwargs["allow_redirects"])
            for path in root.glob("*.json"):
                self.assertNotIn("test-unsplash", path.read_text())
                self.assertNotIn("test-pixabay", path.read_text())

    def test_transport_error_never_exposes_a_key_bearing_request_url(self):
        with tempfile.TemporaryDirectory() as temporary:
            session = Mock()
            session.get.side_effect = requests.ConnectionError(
                "https://pixabay.com/api/?key=private-test-key"
            )
            client = ImageSources(Path(temporary), quota_root=Path(temporary), session=session)
            with patch.dict("os.environ", {"PIXABAY_API_KEY": "private-test-key"}):
                with self.assertRaises(ImageError) as error:
                    client.search("pixabay", "word")
            self.assertNotIn("private-test-key", str(error.exception))

    def test_fresh_benchmark_cache_is_reused_without_an_api_key_or_request(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            quota = root / "quota"
            (quota / "cache").mkdir(parents=True)
            key = hashlib.sha256(json.dumps(["pixabay", "hammock", 5, 1]).encode()).hexdigest()
            (quota / "cache" / f"{key}.json").write_text(
                json.dumps(
                    {
                        "status": "ok",
                        "timestamp": time.time(),
                        "images": [
                            {
                                "id": "photo",
                                "title": "hammock",
                                "preview_url": "https://cdn.pixabay.com/photo.jpg",
                                "page_url": "https://pixabay.com/photos/example/",
                                "creator": "Author",
                            }
                        ],
                    }
                )
            )
            session = Mock()
            client = ImageSources(root / "app", quota_root=quota, session=session)
            with patch.dict("os.environ", {"PIXABAY_API_KEY": ""}):
                result = client.search("pixabay", "hammock")
            self.assertTrue(result["cached"])
            self.assertEqual(result["images"][0]["providerId"], "photo")
            session.get.assert_not_called()

    def test_older_response_headers_do_not_refund_another_inflight_request(self):
        with tempfile.TemporaryDirectory() as temporary:
            budget = RequestBudget(Path(temporary))
            budget.observe("unsplash", {"X-Ratelimit-Remaining": "10"}, 200)
            budget.check("unsplash", 1, reserve=True)
            budget.check("unsplash", 1, reserve=True)
            budget.observe("unsplash", {"X-Ratelimit-Remaining": "9"}, 200)
            self.assertEqual(budget.snapshot()["providers"]["unsplash"]["remaining"], 8)

    def test_llama_is_loopback_only_and_rejects_semantic_headword_substitution(self):
        tags = Mock()
        tags.json.return_value = {
            "models": [{"name": "llama3.1:8b", "details": {"family": "llama"}}]
        }
        result = Mock()
        result.json.return_value = {
            "done": True,
            "response": json.dumps({"query": "man's facial hair"}),
        }
        send = Mock(side_effect=[tags, result])
        with self.assertRaises(ImageError):
            prepare_image_query("chin", [["broda (część ciała)"]], request=send)
        for call in send.call_args_list:
            self.assertTrue(call.args[1].startswith("http://127.0.0.1:11434/"))
            self.assertFalse(call.kwargs["allow_redirects"])
        result.json.return_value = {
            "done": True,
            "response": json.dumps({"query": "chin close up"}),
        }
        self.assertEqual(
            prepare_image_query("chin", [], request=Mock(side_effect=[tags, result])),
            "chin close up",
        )
        result.json.return_value = {
            "done": True,
            "response": json.dumps({"query": "machine close up"}),
        }
        with self.assertRaises(ImageError):
            prepare_image_query("chin", [], request=Mock(side_effect=[tags, result]))


class ImageCacheIntegrationTests(unittest.TestCase):
    resources = fixtures.ImageAuthoringTests.resources
    candidate = fixtures.ImageAuthoringTests.candidate

    def test_diki_preparation_is_automatic_and_a_second_load_reuses_the_asset(self):
        resources, sources = self.resources()
        get = Mock(return_value=picture())
        resources.diki_get = get
        url = "https://www.diki.pl/images-common/words/tree_trunk.jpg"
        candidates = resources.diki_candidates("trunk", [url])
        deadline = time.monotonic() + 3
        while candidates[0]["state"] != "ready" and time.monotonic() < deadline:
            time.sleep(0.01)
            candidates = resources.diki_candidates("trunk", [url])
        self.assertEqual(candidates[0]["state"], "ready")
        resources.diki_candidates("trunk", [url])
        get.assert_called_once_with(url)
        sources.download.assert_not_called()

    def test_corrupt_cached_selection_can_be_prepared_again(self):
        resources, sources = self.resources()
        identifier = self.candidate(resources)
        first = resources.ensure(identifier, "streamline")
        asset = resources.asset(first["assetId"])
        resources.asset_path(f"{asset['id']}.{asset['extension']}").write_bytes(b"corrupt")
        with self.assertRaises(ImageError):
            resources.selected(first, "streamline")
        repaired = resources.ensure(identifier, "streamline")
        self.assertEqual(repaired["assetId"], first["assetId"])
        self.assertEqual(sources.download.call_count, 2)

    def test_same_photo_in_direct_and_assisted_results_reuses_selected_bytes(self):
        resources, sources = self.resources()
        direct = self.candidate(resources)
        selected = resources.ensure(direct, "streamline")
        metadata = resources.candidate(direct)["metadata"]
        assisted = resources.register("streamline", "streamline workflow", metadata)
        self.assertNotEqual(direct, assisted)
        self.assertEqual(resources.ensure(assisted, "streamline")["assetId"], selected["assetId"])
        sources.download.assert_called_once()

    def test_assisted_query_is_cached_and_bound_to_the_selected_meanings(self):
        resources, sources = self.resources()
        resources.llama = Mock(return_value="streamline workflow")
        first = resources.prepare_query("streamline", [["usprawniać"]])
        self.assertEqual(first, resources.prepare_query("streamline", [["usprawniać"]]))
        resources.llama.assert_called_once()
        with self.assertRaises(ImageError):
            resources.search(
                "streamline", "unsplash", query_id=first["id"], meanings=[["other meaning"]]
            )
        sources.search.assert_not_called()
