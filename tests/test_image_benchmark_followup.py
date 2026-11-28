import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.image_benchmark import result_providers, sample_notes
from tools.image_benchmark_llama import generate_queries
from tools.image_benchmark_pdf import manifest
from tools.image_benchmark_quota import QuotaStop, RequestBudget


class ImageBenchmarkFollowupTests(unittest.TestCase):
    def test_sample_excludes_old_ids_and_case_insensitive_words(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "old").mkdir()
            (root / "old" / "sample.json").write_text(
                json.dumps(
                    {
                        "notes": [{"note_id": 1, "word": "sink"}],
                    }
                )
            )
            notes = [
                {
                    "noteId": identifier,
                    "modelName": "Basic [reverse+audio+image]",
                    "fields": {
                        "en_word": {"value": word},
                        "pl_translation": {"value": "meaning"},
                        "image": {"value": ""},
                    },
                }
                for identifier, word in ((1, "sink"), (2, " SINK "), (3, "ladle"))
            ]
            with patch(
                "tools.image_benchmark.anki_read",
                side_effect=[
                    "profile",
                    [1, 2, 3],
                    notes,
                    "profile",
                    "profile",
                ],
            ):
                run = sample_notes(root, 1, 42)
            sample = json.loads((run / "sample.json").read_text())
            self.assertEqual(sample["notes"][0]["word"], "ladle")
            self.assertEqual(sample["excluded_runs"], ["old"])

    def test_llama_queries_have_raw_provenance_and_resume_without_regeneration(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            (run / "sample.json").write_text(
                json.dumps(
                    {
                        "notes": [
                            {
                                "note_id": 1,
                                "word": "stir",
                                "translation": "mieszać",
                                "reference_images": ["private-reference.jpg"],
                            }
                        ]
                    }
                )
            )
            tags = {
                "models": [
                    {
                        "name": "llama3.1:8b",
                        "digest": "digest",
                        "details": {
                            "family": "llama",
                        },
                    }
                ]
            }
            response = {
                "response": json.dumps({"query": "stirring a pot", "rationale": "action"}),
                "done": True,
                "done_reason": "stop",
            }
            with patch(
                "tools.image_benchmark_llama.local_request", side_effect=[tags, response]
            ) as request:
                generate_queries(run, "llama3.1:8b")
                self.assertNotIn("private-reference", json.dumps(request.call_args.kwargs))
            self.assertEqual(
                json.loads((run / "queries.json").read_text())["1"]["query"], "stirring a pot"
            )
            self.assertEqual(
                json.loads((run / "llama-generation.json").read_text())["digest"], "digest"
            )
            with patch("tools.image_benchmark_llama.local_request", return_value=tags) as request:
                generate_queries(run, "llama3.1:8b")
                request.assert_called_once_with("GET", "/api/tags")

    def test_provider_quota_survives_new_client_and_stops_at_reserve(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch("external_apis.image_quota.time.time", return_value=1000):
                budget = RequestBudget(root)
                budget.observe("unsplash", {"X-Ratelimit-Remaining": "4"}, 200)
                budget.check("unsplash", 1, reserve=True)
                RequestBudget(root).check("unsplash", 1, reserve=True)
                with self.assertRaises(QuotaStop):
                    RequestBudget(root).check("unsplash", 1, reserve=True)
                self.assertEqual(len(budget.snapshot()["events"]), 2)

    def test_daily_limit_and_retry_after_stop_requests_before_transport(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch("external_apis.image_quota.time.time", return_value=1000):
                budget = RequestBudget(root)
                budget.observe("pixabay", {"Retry-After": "120"}, 429)
                with self.assertRaises(QuotaStop):
                    budget.check("pixabay", 1, reserve=True)
            with patch("external_apis.image_quota.time.time", return_value=1121):
                with patch("external_apis.image_quota.SEARCH_DAILY_LIMIT", 1):
                    budget.check("pixabay", 1, reserve=True)
                    with self.assertRaises(QuotaStop):
                        budget.check("pixabay", 1, reserve=True)

    def test_five_result_pdf_keeps_all_ranks_and_legacy_provider_inference(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            asset = run / "image.jpg"
            asset.write_bytes(b"image")
            image = {
                "id": "photo",
                "local_preview": "image.jpg",
                "creator": "author",
                "license": "license",
                "license_url": "",
                "page_url": "https://example.com",
            }
            results = {
                "providers": ["unsplash", "pixabay"],
                "images_per_search": 5,
                "queries": {},
                "searches": {
                    "1/direct/unsplash": {
                        "provider": "unsplash",
                        "status": "ok",
                        "images": [image] * 5,
                    },
                },
            }
            sample = {"notes": [{"note_id": 1, "word": "word", "translation": "meaning"}]}
            data = manifest(run, sample, results, {"photo": "image.jpg"})
            rows = data["notes"][0]["rows"]
            self.assertEqual(len(rows), 2)
            self.assertEqual(len(rows[0]["cells"]), 10)
            self.assertTrue(rows[0]["cells"][4]["path"])
            self.assertFalse(rows[0]["cells"][5]["path"])
            self.assertEqual(
                result_providers(
                    {
                        "searches": {
                            "legacy": {"provider": "commons"},
                            "legacy2": {"provider": "unsplash"},
                        }
                    }
                ),
                ["unsplash", "commons"],
            )
