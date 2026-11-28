import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from tools.image_benchmark import BenchmarkError
from tools.image_benchmark_pdf import asset_path, flush_download_events, unsplash_assets
from tools.image_benchmark_quota import QuotaStop


class ImageBenchmarkPDFTests(unittest.TestCase):
    def test_download_tracking_survives_interruption_and_cached_export_is_offline(self):
        image = {"id": "photo-one", "preview_url": "https://images.unsplash.com/test?ixid=original"}
        results = {
            "searches": {
                "direct": {"provider": "unsplash", "images": [image]},
                "prepared": {"provider": "unsplash", "images": [image]},
            }
        }
        client = MagicMock()
        client.download.side_effect = BenchmarkError("Interrupted image download")
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            with patch.dict("os.environ", {"UNSPLASH_ACCESS_KEY": "test-key"}):
                with patch("tools.image_benchmark_pdf.ImageSearch", return_value=client):
                    with self.assertRaisesRegex(BenchmarkError, "Interrupted"):
                        unsplash_assets(run, results, download=True)
                    ledger_path = run / "pdf" / "unsplash" / "downloads.json"
                    self.assertTrue(
                        json.loads(ledger_path.read_text())["photo-one"]["download_tracked"]
                    )

                    def download(_url, destination, **_kwargs):
                        destination.with_suffix(".jpg").write_bytes(b"test image")
                        return "assets/photo-one.jpg"

                    client.download.side_effect = download
                    self.assertEqual(
                        unsplash_assets(run, results, download=True),
                        {
                            "photo-one": "unsplash/photo-one.jpg",
                        },
                    )
                    # Two search slots share one photo; an interrupted fetch does not retrack it.
                    client.request.assert_called_once()
                    self.assertIn("ixid=original", client.request.call_args.args[1])
                with patch("tools.image_benchmark_pdf.ImageSearch") as factory:
                    self.assertEqual(
                        unsplash_assets(run, results, download=False),
                        {
                            "photo-one": "unsplash/photo-one.jpg",
                        },
                    )
                    factory.assert_not_called()
            self.assertNotIn("test-key", ledger_path.read_text())

    def test_pdf_asset_paths_cannot_escape_run_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            run = parent / "run"
            run.mkdir()
            (parent / "outside.jpg").write_bytes(b"outside")
            (run / "linked.jpg").symlink_to(parent / "outside.jpg")
            for relative in ("../outside.jpg", "linked.jpg", "missing.jpg"):
                with self.assertRaises(BenchmarkError):
                    asset_path(run, relative)

    def test_quota_defers_export_events_without_losing_images_then_flushes_once(self):
        image = {"id": "photo-one", "preview_url": "https://images.unsplash.com/test?ixid=original"}
        results = {"searches": {"direct": {"provider": "unsplash", "images": [image]}}}
        client = MagicMock()
        client.request.side_effect = QuotaStop("reserve")
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            (run / "results.json").write_text(json.dumps(results))

            def download(_url, destination, **_kwargs):
                destination.with_suffix(".jpg").write_bytes(b"image")
                return "assets/photo-one.jpg"

            client.download.side_effect = download
            with patch.dict("os.environ", {"UNSPLASH_ACCESS_KEY": "test-key"}):
                with patch("tools.image_benchmark_pdf.ImageSearch", return_value=client):
                    paths = unsplash_assets(run, results, download=True)
                    self.assertEqual(paths["photo-one"], "unsplash/photo-one.jpg")
                    ledger_path = run / "pdf" / "unsplash" / "downloads.json"
                    self.assertTrue(
                        json.loads(ledger_path.read_text())["photo-one"]["download_pending"]
                    )
                    self.assertEqual(flush_download_events(run), 2)
                    client.request.side_effect = None
                    self.assertEqual(flush_download_events(run), 0)
                    ledger = json.loads(ledger_path.read_text())
                    self.assertTrue(ledger["photo-one"]["download_tracked"])
                    self.assertNotIn("download_pending", ledger["photo-one"])
                    calls = client.request.call_count
                    self.assertEqual(flush_download_events(run), 0)
                    self.assertEqual(client.request.call_count, calls)
