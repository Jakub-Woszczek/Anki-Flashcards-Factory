"""Remote picture preparation with real API/transfer code and no live integrations."""

import copy
import io
import json
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from backend.remote_preparation import RemotePreparation
from deploy.northflank.config import Config
from external_apis.diki_images import image_key, image_plans
from external_apis.diki_remote import RemoteError
from external_apis.diki_transfer import digest, validate_manifest
from external_apis.image_resources import ImageResources
from tests.test_diki_resources import HTML, response
from tests.test_image_authoring import picture
from tests.test_remote_preparation import RemoteFixture

GALLERY = (Path(__file__).parent / "diki_cases" / "image-entries.html").read_bytes()


class TestRemoteImages(RemoteFixture):
    def setUp(self):
        super().setUp()
        self.sources, self.local_get = Mock(), Mock()
        self.images = ImageResources(
            root=self.root / "pictures",
            sources=self.sources,
            diki_get=self.local_get,
            track_usage=False,
        )
        self.addCleanup(self.images.close)
        self.client._images = self.images
        self.client.preserve_existing = True
        self.local._save("trunk", "html", GALLERY, 200, "fixture", True)
        self.plans = image_plans(GALLERY, "trunk")
        self.jpeg = picture()
        self.get.side_effect = lambda url, **kwargs: response(self.jpeg)

    def ready_images(self, *, priority="buffer"):
        self.assertEqual(
            self.client.submit_images(["trunk"], self.local, priority=priority)["queued"], 2
        )
        self.service.run_cycle()
        self.assertEqual(self.service.status()["readyImageOnly"], 2)

    def test_imports_normalized_images_for_the_offline_picker_and_cleans_remote_payloads(self):
        self.ready_images()
        status = self.service.status()
        self.assertEqual(status["readyHtml"]["total"], 0)
        self.assertEqual(status["readyAudioOnly"], 0)
        envelope = self.service.next_transfer()
        self.assertEqual(envelope["manifest"]["protocol"], 3)
        self.assertTrue(
            all("html" not in item for body in self.adapter.job_bodies for item in body["items"])
        )
        self.assertEqual(self.client.pull(self.local)["transfersAcknowledged"], 1)
        urls = [plan["url"] for plan in self.plans]
        candidates = self.images.diki_candidates("trunk", urls)
        self.assertEqual([item["state"] for item in candidates], ["ready", "ready"])
        self.assertEqual([(item["width"], item["height"]) for item in candidates], [(800, 400)] * 2)
        for item in candidates:
            self.assertTrue(self.images.asset_bytes(item["assetId"]))
        self.local_get.assert_not_called()
        self.sources.download.assert_not_called()
        self.assertEqual(self.service.status()["storedBytes"], 0)
        self.assertEqual(self.get.call_count, 2)
        for plan in self.plans:
            self.assertFalse(self.service.resources.path(image_key(plan["url"]), "image").exists())
        self.assertEqual(self.client.submit_images(["trunk"], self.local)["queued"], 0)

    def test_manual_pull_also_verifies_images_before_ack(self):
        self.client.preserve_existing = False
        self.ready_images()
        self.client.pull(self.local)
        self.assertTrue(
            all(self.images.diki_prepared(plan, require_asset=True) for plan in self.plans)
        )

    def test_interruption_and_lost_ack_reuse_staged_images(self):
        self.ready_images()
        self.adapter.fail_blob_once = "/image"
        with self.assertRaises(RemoteError):
            self.client.pull(self.local)
        self.assertFalse(any(path.endswith("/ack") for _, path in self.adapter.calls))
        self.assertEqual(self.service.status()["readyImageOnly"], 2)
        self.adapter.fail_ack_once = True
        with self.assertRaises(RemoteError):
            self.client.pull(self.local)
        transferred = self.adapter.blob_bytes
        self.client.pull(self.local)
        self.assertEqual(self.adapter.blob_bytes, transferred)
        self.assertEqual(self.get.call_count, 2)

    def test_failed_image_commit_never_acknowledges_and_can_resume(self):
        self.ready_images()
        with patch.object(self.images, "_store_asset", side_effect=OSError("fake disk failure")):
            with self.assertRaises(RemoteError):
                self.client.pull(self.local)
        self.assertEqual(self.service.status()["readyImageOnly"], 2)
        self.assertFalse(any(path.endswith("/ack") for _, path in self.adapter.calls))
        transferred = self.adapter.blob_bytes
        self.client.pull(self.local)
        self.assertEqual(self.adapter.blob_bytes, transferred)

    def test_corrupt_image_transfer_never_reaches_the_cache_or_ack(self):
        self.ready_images()
        self.adapter.corrupt_blob_once = True
        with self.assertRaisesRegex(RemoteError, "checksum"):
            self.client.pull(self.local)
        self.assertFalse(any(path.endswith("/ack") for _, path in self.adapter.calls))
        self.assertFalse(any(self.images.diki_prepared(plan) for plan in self.plans))
        self.client.pull(self.local)

    def test_missing_pictures_have_durable_html_bound_receipts(self):
        self.get.side_effect = lambda url, **kwargs: response(b"missing", status=404)
        self.ready_images()
        self.client.pull(self.local)
        self.assertTrue(all(self.images.diki_prepared(plan) for plan in self.plans))
        reopened = ImageResources(root=self.images.root, sources=Mock(), track_usage=False)
        self.addCleanup(reopened.close)
        self.assertTrue(all(reopened.diki_prepared(plan) for plan in self.plans))
        self.assertEqual(self.client.submit_images(["trunk"], self.local)["queued"], 0)
        changed = GALLERY + b"<!-- new retained page -->"
        self.local._save("trunk", "html", changed, 200, "fixture", True)
        self.get.side_effect = lambda url, **kwargs: response(self.jpeg)
        self.assertEqual(self.client.submit_images(["trunk"], self.local)["queued"], 2)
        self.service.run_cycle()
        self.client.pull(self.local)
        self.assertTrue(
            all(reopened.diki_prepared(plan, require_asset=True) for plan in self.plans)
        )

    def test_old_ack_does_not_remove_a_new_image_generation(self):
        self.get.side_effect = lambda url, **kwargs: response(b"missing", status=404)
        self.ready_images()
        envelope = self.service.next_transfer()
        old = envelope["manifest"]["items"][0]
        plan = dict(old["imagePlan"], htmlDigest="a" * 64)
        self.service.submit([{"word": old["word"], "need_audio": False, "image_plan": plan}])
        self.assertEqual(self.service.next_transfer(), envelope)
        self.service.acknowledge(envelope["manifest"]["id"], envelope["digest"])
        self.service.acknowledge(envelope["manifest"]["id"], envelope["digest"])
        with self.service.resources.db() as db:
            current = db.execute(
                "SELECT * FROM remote_jobs WHERE word=?", (old["word"],)
            ).fetchone()
        self.assertNotEqual(current["id"], old["id"])
        self.assertEqual(current["state"], "queued")
        self.assertEqual(json.loads(current["image_plan"]), plan)

    def test_provenance_change_blocks_before_downloading_or_acknowledging(self):
        self.ready_images()
        self.local._save("trunk", "html", GALLERY + b"<!-- changed -->", 200, "fixture", True)
        with self.assertRaisesRegex(RemoteError, "retained selected-entry HTML"):
            self.client.pull(self.local)
        self.assertFalse(
            any("/files/" in path or path.endswith("/ack") for _, path in self.adapter.calls)
        )

    def test_unadvertised_allowlisted_image_is_still_rejected_locally(self):
        plan = dict(self.plans[0], url="https://www.diki.pl/images-common/words/unadvertised.jpg")
        self.service.submit(
            [{"word": image_key(plan["url"]), "need_audio": False, "image_plan": plan}]
        )
        self.service.run_cycle()
        with self.assertRaisesRegex(RemoteError, "selected-entry HTML"):
            self.client.pull(self.local)
        self.assertFalse(any(path.endswith("/ack") for _, path in self.adapter.calls))

    def test_invalid_images_fail_independently_of_html_work(self):
        self.service.config.max_attempts = 1
        self.get.side_effect = lambda url, **kwargs: response(
            b"not a JPEG" if url.endswith(".jpg") else HTML
        )
        self.client.submit_images(["trunk"], self.local)
        self.service.submit([{"word": "take", "need_audio": False, "priority": "coverage"}])
        self.service.run_cycle()
        self.assertEqual(self.service.status()["jobs"], {"failed": 2, "ready": 1})
        self.assertEqual(self.service.status()["readyHtml"]["total"], 1)
        self.assertEqual(self.service.status()["readyImageOnly"], 0)
        with self.service.resources.db() as db:
            errors = {
                row["error"]
                for row in db.execute("SELECT error FROM remote_jobs WHERE state='failed'")
            }
        self.assertIn("Diki image is not a recognized JPEG or PNG", errors)

    def test_diki_png_under_jpg_url_downloads_and_imports(self):
        png = picture(mode="RGBA")
        self.get.side_effect = lambda url, **kwargs: response(png)
        self.ready_images()
        self.client.pull(self.local)
        candidates = self.images.diki_candidates("trunk", [plan["url"] for plan in self.plans])
        self.assertEqual([candidate["state"] for candidate in candidates], ["ready", "ready"])
        self.assertEqual([(item["width"], item["height"]) for item in candidates], [(800, 400)] * 2)
        for candidate in candidates:
            self.assertTrue(self.images.asset_bytes(candidate["assetId"]))

    def test_explicit_image_retry_bypasses_accepted_goal_receipt(self):
        self.service.config.max_attempts = 1
        self.get.side_effect = lambda url, **kwargs: response(b"invalid image")
        self.client.submit_images(["trunk"], self.local)
        self.service.run_cycle()
        self.assertEqual(self.service.status()["jobs"], {"failed": 2})
        self.assertEqual(self.client.submit_images(["trunk"], self.local)["queued"], 0)
        png = picture(mode="RGBA")
        self.get.side_effect = lambda url, **kwargs: response(png)
        retried = self.client.submit_images(["trunk"], self.local, retry_failed=True)
        self.assertEqual(retried["queued"], 2)
        self.service.run_cycle()
        self.assertEqual(self.service.status()["jobs"], {"ready": 2})

    def test_diki_image_validation_reports_distinct_format_and_size_errors(self):
        from external_apis.diki_images import validate_diki_image

        unsupported = io.BytesIO()
        Image.new("RGB", (2, 2)).save(unsupported, format="GIF")
        with self.assertRaisesRegex(ValueError, "Unsupported Diki image format: GIF"):
            validate_diki_image(unsupported.getvalue())
        oversized = picture((5001, 5000))
        with self.assertRaisesRegex(ValueError, "exceeds 24 megapixels: 5001 × 5000"):
            validate_diki_image(oversized)

    def test_images_share_request_budget_and_rate_limit_does_not_mean_missing(self):
        self.service.config.requests_per_day = 1
        self.client.submit_images(["trunk"], self.local)
        self.service.run_cycle()
        self.assertEqual(self.get.call_count, 1)
        self.assertEqual(self.service.status()["requestsToday"], 1)
        self.assertEqual(self.service.status()["readyImageOnly"], 1)
        self.service.config.requests_per_day = 800
        self.clock.now += 86400
        self.get.side_effect = lambda url, **kwargs: response(b"rate limited", status=429)
        self.service.run_cycle()
        self.assertEqual(self.get.call_count, 2)
        self.assertEqual(self.service.status()["readyImageOnly"], 1)
        self.assertEqual(self.service.status()["jobs"]["queued"], 1)

    def test_accepted_goals_and_priority_promotion_survive_restart(self):
        self.client.submit_images(["trunk"], self.local, priority="source_backlog")
        count = len(self.adapter.job_bodies)
        self.client.submit_images(["trunk"], self.local, priority="source_backlog")
        self.assertEqual(len(self.adapter.job_bodies), count)
        self.client.submit_images(["trunk"], self.local, priority="buffer")
        with self.service.resources.db() as db:
            self.assertEqual(
                [row[0] for row in db.execute("SELECT priority FROM remote_jobs")], [0, 0]
            )
        restarted = self.make_service()
        self.assertEqual(restarted.status()["jobs"], {"queued": 2})

    def test_existing_picture_assets_are_reused_without_remote_submission(self):
        for plan in self.plans:
            self.images.import_diki(plan, self.jpeg)
        self.client.submit_images(["trunk"], self.local)
        self.assertEqual(self.adapter.calls, [])
        self.get.assert_not_called()

    def test_api_and_manifest_reject_invalid_image_plans_and_old_protocol_images(self):
        valid = {
            "word": image_key(self.plans[0]["url"]),
            "need_audio": False,
            "image_plan": self.plans[0],
        }
        bad_url = dict(self.plans[0], url="https://localhost/private.jpg")
        cases = [
            dict(valid, image_plan=bad_url),
            dict(valid, word="trunk"),
            dict(valid, need_audio=True),
            dict(valid, priority="coverage"),
            dict(valid, image_plan=dict(self.plans[0], discoveryVersion=True)),
        ]
        for item in cases:
            with self.subTest(item=item):
                with self.assertRaisesRegex(RemoteError, "HTTP 422"):
                    self.client._json("POST", "/v1/jobs", json={"items": [item]})
        self.ready_images()
        envelope = self.service.next_transfer()
        for mutate in (
            lambda manifest: manifest.update(protocol=2),
            lambda manifest: manifest["items"][0]["resources"][0].update(
                source="https://example.com/a.jpg"
            ),
            lambda manifest: manifest["items"][0]["resources"][0].update(size=6 * 1024 * 1024),
        ):
            changed = copy.deepcopy(envelope)
            mutate(changed["manifest"])
            changed["digest"] = digest(changed["manifest"])
            with self.assertRaises(ValueError):
                validate_manifest(changed)

    def test_coordinator_prepares_images_in_both_source_tiers(self):
        words = self.root / "words"
        words.mkdir()
        source = words / "main.txt"
        content = "trunk\n" + "filler\n" * 99 + "boot\n"
        source.write_text(content)
        self.local._save("boot", "html", GALLERY, 200, "fixture", True)
        preparation = RemotePreparation(
            self.local.root,
            Mock(),
            words_dir=words,
            inventory_loader=lambda: {
                "words": ["coverage", "trunk", "boot"],
                "imageFreeWords": ["trunk", "boot"],
            },
        )
        preparation.reconcile(self.client, self.local)
        records = [item for body in self.adapter.job_bodies for item in body["items"]]
        pictures = [item for item in records if "image_plan" in item]
        self.assertEqual(
            [(item["image_plan"]["query"], item["priority"]) for item in pictures],
            [("trunk", "buffer"), ("trunk", "buffer"), ("boot", "source_backlog")],
        )
        coverage = next(item for item in records if item["word"] == "coverage")
        self.assertEqual(
            coverage, {"word": "coverage", "need_audio": False, "priority": "coverage"}
        )
        self.assertEqual(source.read_text(), content)
        self.get.assert_not_called()

    def test_existing_note_backfill_uses_cached_html_and_imports_remote_jpegs(self):
        words = self.root / "words"
        words.mkdir()
        self.local._save("boot", "html", GALLERY, 200, "fixture", True)
        self.local._save("plain", "html", HTML, 200, "fixture", True)
        late_gallery = GALLERY.replace(b"boot", b"later").replace(b"dictpict", b"dic&#116;pict")
        self.get.side_effect = lambda url, **kwargs: response(
            self.jpeg if url.endswith(".jpg") else late_gallery
        )
        inventory = {"words": ["trunk", "boot", "plain", "later"]}
        preparation = RemotePreparation(
            self.local.root,
            Mock(),
            words_dir=words,
            inventory_loader=lambda: inventory,
        )
        preparation.reconcile(self.client, self.local)
        # Older inventories can still queue missing HTML, but cannot identify image-free notes.
        self.assertEqual(
            [item for body in self.adapter.job_bodies for item in body["items"]],
            [{"word": "later", "need_audio": False, "priority": "coverage"}],
        )
        inventory["imageFreeWords"] = ["trunk", "plain", "later"]
        preparation.reconcile(self.client, self.local)
        first_picture_batch = self.adapter.job_bodies[-1]["items"]
        self.assertEqual(len(first_picture_batch), 2)
        self.assertTrue(
            all(
                item["priority"] == "source_backlog"
                and not item["need_audio"]
                and item["image_plan"]["query"] == "trunk"
                for item in first_picture_batch
            )
        )
        self.assertEqual(len(self.adapter.job_bodies), 2)
        self.get.assert_not_called()
        self.service.run_cycle()
        self.client.pull(self.local, startup=True)
        self.assertTrue(
            all(self.images.diki_prepared(plan, require_asset=True) for plan in self.plans)
        )
        preparation.reconcile(self.client, self.local)
        later_picture = self.adapter.job_bodies[-1]["items"]
        self.assertEqual(len(later_picture), 1)
        self.assertEqual(later_picture[0]["image_plan"]["query"], "later")
        self.assertEqual(len(self.adapter.job_bodies), 3)
        self.service.run_cycle()
        self.client.pull(self.local, startup=True)
        self.assertTrue(
            self.images.diki_prepared(later_picture[0]["image_plan"], require_asset=True)
        )
        preparation.reconcile(self.client, self.local)
        self.assertEqual(len(self.adapter.job_bodies), 3)
        self.assertEqual(self.get.call_count, 4)
        self.local_get.assert_not_called()

    def test_older_worker_reports_media_error_without_starving_coverage(self):
        words = self.root / "words"
        words.mkdir()
        (words / "main.txt").write_text("trunk\n")
        with patch.object(self.client, "status", return_value={"schedulingVersion": 1}):
            preparation = RemotePreparation(
                self.local.root,
                Mock(),
                words_dir=words,
                inventory_loader=lambda: {"words": ["coverage"]},
            )
            preparation.reconcile(self.client, self.local)
        self.assertIn("Update the remote worker", preparation.status()["submissionError"])
        self.assertTrue(
            any(
                item["word"] == "coverage"
                for body in self.adapter.job_bodies
                for item in body["items"]
            )
        )

    def test_default_budget_is_800_requests_and_runtime_remains_3600_seconds(self):
        self.assertEqual(Config(self.root / "budget", "x" * 40).requests_per_day, 800)
        self.assertEqual(Config(self.root / "budget", "x" * 40).work_seconds_per_day, 3600)
        with patch.dict(
            "os.environ",
            {
                "REMOTE_DATA_DIR": str(self.root / "budget"),
                "REMOTE_API_TOKEN": "x" * 40,
                "REMOTE_ALLOW_EPHEMERAL": "1",
            },
        ):
            with patch.dict("os.environ") as environment:
                environment.pop("REMOTE_REQUESTS_PER_DAY", None)
                self.assertEqual(Config.from_env().requests_per_day, 800)
