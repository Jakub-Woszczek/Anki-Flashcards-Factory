import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

from tools.image_benchmark import (
    IMAGE_MODEL,
    BenchmarkError,
    ImageSearch,
    anki_read,
    image_extension,
    run_searches,
    sample_notes,
)


class ImageBenchmarkTests(unittest.TestCase):
    def test_mutating_anki_actions_are_rejected_before_transport(self):
        with patch("tools.image_benchmark.requests.post") as post:
            for action in ("addNote", "updateNoteFields", "changeDeck", "storeMediaFile", "sync"):
                with self.assertRaises(BenchmarkError):
                    anki_read(action)
            post.assert_not_called()

    def test_profile_change_rejects_sample_before_publishing(self):
        note = {
            "noteId": 1,
            "modelName": IMAGE_MODEL,
            "fields": {
                "en_word": {"value": "sink"},
                "pl_translation": {"value": "zlew"},
                "image": {"value": ""},
            },
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch(
                "tools.image_benchmark.anki_read",
                side_effect=[
                    "profile-one",
                    [1],
                    [note],
                    "profile-two",
                ],
            ):
                with self.assertRaisesRegex(BenchmarkError, "profile changed"):
                    sample_notes(root, 1, 42)
            self.assertEqual(list(root.iterdir()), [])

    def test_search_cache_reuses_success_and_expires_after_24_hours(self):
        with tempfile.TemporaryDirectory() as temporary:
            client = ImageSearch(Path(temporary), pause=0)
            with patch.object(client, "fetch", return_value=[{"id": "one"}]) as fetch:
                with patch("tools.image_benchmark.time.time", return_value=1000):
                    self.assertFalse(client.search("pixabay", "sink", 3)["cached"])
                    self.assertTrue(client.search("pixabay", "sink", 3)["cached"])
                self.assertEqual(fetch.call_count, 1)
                with patch("tools.image_benchmark.time.time", return_value=87401):
                    self.assertFalse(client.search("pixabay", "sink", 3)["cached"])
                self.assertEqual(fetch.call_count, 2)

    def test_secret_bearing_transport_errors_are_redacted_and_not_cached(self):
        with tempfile.TemporaryDirectory() as temporary:
            client = ImageSearch(Path(temporary), pause=0)
            client.session.request = MagicMock(
                side_effect=requests.ConnectionError("https://pixabay.com/api/?key=personal-secret")
            )
            with patch.dict("os.environ", {"PIXABAY_API_KEY": "personal-secret"}):
                result = client.search("pixabay", "sink", 3)
            self.assertEqual(result["status"], "error")
            self.assertNotIn("personal-secret", json.dumps(result))
            self.assertEqual(list(client.cache.iterdir()), [])

    def test_empty_results_are_distinct_from_access_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            client = ImageSearch(Path(temporary), pause=0)
            with patch.object(client, "fetch", return_value=[]):
                self.assertEqual(client.search("commons", "nothing", 3)["status"], "empty")
            with patch.object(client, "fetch", side_effect=BenchmarkError("HTTP 401")):
                self.assertEqual(client.search("commons", "other", 3)["status"], "error")

    def test_media_hosts_redirects_and_non_images_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            client = ImageSearch(Path(temporary), pause=0)
            client.session.get = MagicMock()
            destination = Path(temporary) / "preview"
            for url in (
                "http://127.0.0.1/private",
                "https://evil.example/image.jpg",
                "https://cdn.pixabay.com@evil.example/image.jpg",
            ):
                with self.assertRaises(BenchmarkError):
                    client.download(url, destination)
            client.session.get.assert_not_called()
            response = client.session.get.return_value.__enter__.return_value
            response.status_code = 302
            with self.assertRaisesRegex(BenchmarkError, "302"):
                client.download("https://cdn.pixabay.com/image.jpg", destination)
            self.assertFalse(client.session.get.call_args.kwargs["allow_redirects"])
            response.status_code = 200
            response.headers = {"Content-Type": "image/jpeg"}
            response.iter_content.return_value = [b"\xff\xd8\xffimage"]
            self.assertEqual(
                client.download("https://thumb.wikimedia.org/image.jpg", destination),
                "assets/preview.jpg",
            )
            with self.assertRaises(BenchmarkError):
                image_extension(b"<html><script>not an image</script></html>")

    def test_resume_uses_saved_results_and_escapes_report_content(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            (run / "sample.json").write_text(
                json.dumps(
                    {
                        "model": IMAGE_MODEL,
                        "population": 1,
                        "seed": 42,
                        "notes": [
                            {
                                "note_id": 1,
                                "word": "<script>sink</script>",
                                "translation": "zlew",
                                "model": IMAGE_MODEL,
                                "reference_images": [],
                            }
                        ],
                    }
                )
            )
            client = MagicMock()
            client.search.side_effect = lambda provider, query, count: {
                "provider": provider,
                "query": query,
                "status": "empty",
                "images": [],
                "elapsed_seconds": 0.1,
                "cached": False,
            }
            with patch("tools.image_benchmark.anki_read") as read:
                run_searches(run, client, 3)
                run_searches(run, client, 3)
                read.assert_not_called()
            self.assertEqual(client.search.call_count, 2)
            report = (run / "report.md").read_text()
            self.assertNotIn("<script>", report)
            self.assertIn("&lt;script&gt;", report)
            # Explicit retries touch failed searches only, and preserve the original error.
            saved = json.loads((run / "results.json").read_text())
            saved["searches"]["1/direct/pixabay"].update(status="error", error="HTTP 429")
            (run / "results.json").write_text(json.dumps(saved))
            run_searches(run, client, 3, retry_errors=True)
            self.assertEqual(client.search.call_count, 3)
            retried = json.loads((run / "results.json").read_text())["searches"]["1/direct/pixabay"]
            self.assertEqual(retried["status"], "empty")
            self.assertEqual(retried["previous_attempts"][0]["error"], "HTTP 429")
            # Changing experiment settings cannot silently reuse incompatible results.
            with self.assertRaisesRegex(BenchmarkError, "changed"):
                run_searches(run, client, 2)


if __name__ == "__main__":
    unittest.main()
