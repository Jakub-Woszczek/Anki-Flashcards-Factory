import base64
import copy
import json
import tempfile
from pathlib import Path
from typing import Any
from unittest import TestCase
from unittest.mock import Mock

from bs4 import BeautifulSoup
from fastapi.testclient import TestClient

from backend.remote_preparation import RemotePreparation
from backend.routing import NORMAL_MODEL, DeckRouting
from backend.services import FactoryService, ServiceError
from backend.storage import SessionStore
from backend.verb_forms import DECK, MODEL
from backend.word_completion import WordCompletion
from deploy.northflank.app import create_app
from deploy.northflank.config import Config
from deploy.northflank.service import DownloadService
from external_apis.diki_api import DikiApi, resolve_lookup
from external_apis.diki_audio import validate_audio_plan
from external_apis.diki_remote import RemoteDownloads, RemoteError
from external_apis.diki_resources import DikiResources
from external_apis.diki_transfer import html_source, validate_item_content
from external_apis.diki_verb_forms import (
    audio_key,
    form_audio_html,
    parse_block,
    recording_plans,
    render_forms,
    restore_sources,
    select_forms,
)
from tests.test_diki_remote import TOKEN, URL, ApiAdapter
from tests.test_diki_resources import MP3, Clock, response
from tests.test_routing import RoutingAnki
from tools.verb_forms_setup import VERB_FORMS_HINT_CSS, model_definition, setup

HTML = (Path(__file__).parent / "diki_cases" / "verb-forms.html").read_text()


def draft_for(*indices):
    result = resolve_lookup(HTML, "weave")
    groups = FactoryService._translation_groups(result.translations, result.meanings)
    for index in indices:
        groups[index][0]["selected"] = True
    return {
        "word": "weave",
        "resolvedWord": "weave",
        "lookupQuery": "weave",
        "verbFormsVersion": 1,
        "groups": groups,
    }


def form(text, tense="past tense", dialect="", urls=()):
    return {"text": text, "tense": tense, "dialect": dialect, "urls": list(urls)}


def content_text(value):
    content = BeautifulSoup(value, "html.parser").select_one(".verb-forms-hint-content")
    assert content is not None
    return content.get_text(" ", strip=True)


class VerbParsingTests(TestCase):
    def test_meaning_identity_distinguishes_conjugations_and_noun_section(self):
        meanings = resolve_lookup(HTML, "weave").meanings
        forms, issues = select_forms(draft_for(0)["groups"], meanings)
        self.assertEqual(
            content_text(render_forms(forms)),
            "past tense: wove past participle: woven",
        )
        self.assertEqual(issues, [])
        self.assertEqual(select_forms(draft_for(1)["groups"], meanings), ([], []))
        forms, issues = select_forms(draft_for(2)["groups"], meanings)
        self.assertEqual(
            content_text(render_forms(forms)),
            "past tense: weaved past participle: weaved",
        )
        self.assertIn("missing_recording", issues)
        self.assertNotEqual(
            meanings[0].get("source", {})["entry"], meanings[2].get("source", {})["entry"]
        )

    def test_conflicting_selected_meanings_are_not_silently_combined(self):
        forms, issues = select_forms(
            draft_for(0, 2)["groups"], resolve_lookup(HTML, "weave").meanings
        )
        self.assertEqual(forms, [])
        self.assertIn("conflicting_selected_conjugations", issues)

    def test_complex_participle_moves_both_tenses_into_the_dialect_grid(self):
        forms = [
            form("shrank", dialect="BrE"),
            form("shrunk", dialect="BrE"),
            form("shrank", dialect="AmE"),
            form("shrunk", dialect="AmE"),
            form("shrunk", "past participle", "BrE"),
            form("shrunk", "past participle", "AmE"),
            form("shrunken", "past participle", "AmE"),
        ]
        grid = BeautifulSoup(render_forms(forms), "html.parser")
        self.assertEqual(
            [cell.get_text() for cell in grid.select("thead th")], ["Dialect", "Br", "Amer"]
        )
        rows = grid.select("tbody tr")
        self.assertEqual(len(rows), 2)
        self.assertEqual([cell.get_text() for cell in rows[0].select("th")], ["past tense:"])
        self.assertEqual(
            [
                [word.get_text() for word in cell.select(".verb-form-variant")]
                for cell in rows[0].select("td")
            ],
            [["shrank", "shrunk"], ["shrank", "shrunk"]],
        )
        self.assertEqual(
            [
                [word.get_text() for word in cell.select(".verb-form-variant")]
                for cell in rows[1].select("td")
            ],
            [["shrunk"], ["shrunk", "shrunken"]],
        )

    def test_unqualified_alternatives_are_common_and_partial_tenses_are_allowed(self):
        grid = BeautifulSoup(
            render_forms([form("sprang"), form("sprung", dialect="AmE")]), "html.parser"
        )
        rows = grid.select("tbody tr")
        self.assertEqual(
            [
                [word.get_text() for word in cell.select(".verb-form-variant")]
                for cell in rows[0].select("td")
            ],
            [["sprang"], ["sprang", "sprung"]],
        )
        self.assertEqual([cell.get_text() for cell in rows[1].select("td")], ["", ""])
        self.assertEqual(
            content_text(render_forms([form("burst"), form("burst", "past participle")])),
            "past tense: burst past participle: burst",
        )
        self.assertEqual(render_forms([]), "")

    def test_one_shared_extra_alternative_is_the_grid_boundary(self):
        simple = [form("gnawed"), form("gnawed", "past participle")]
        self.assertNotIn("<table", render_forms(simple))
        complex_forms = [*simple, form("gnawn", "past participle")]
        grid = BeautifulSoup(render_forms(complex_forms), "html.parser")
        rows = grid.select("tbody tr")
        self.assertEqual(
            [
                [word.get_text() for word in cell.select(".verb-form-variant")]
                for cell in rows[0].select("td")
            ],
            [["gnawed"], ["gnawed"]],
        )
        self.assertEqual(
            [
                [word.get_text() for word in cell.select(".verb-form-variant")]
                for cell in rows[1].select("td")
            ],
            [["gnawed", "gnawn"], ["gnawed", "gnawn"]],
        )

    def test_one_form_per_cell_still_grids_different_dialect_spellings(self):
        forms = [
            form(spelling, tense, dialect)
            for tense in ("past tense", "past participle")
            for spelling, dialect in (("initialled", "BrE"), ("initialed", "AmE"))
        ]
        grid = BeautifulSoup(render_forms(forms), "html.parser")
        self.assertEqual(
            [[cell.get_text() for cell in row.select("td")] for row in grid.select("tbody tr")],
            [["initialled", "initialed"], ["initialled", "initialed"]],
        )

    def test_duplicate_dialect_metadata_and_missing_audio_do_not_trigger_grid(self):
        forms = [
            form("held", "past tense", "BrE"),
            form("held", "past tense", "AmE"),
            form("held", "past tense", "BrE"),
            form("held", "past participle"),
        ]
        self.assertEqual(
            content_text(render_forms(forms)),
            "past tense: held past participle: held",
        )

    def test_grid_keeps_audio_attached_to_each_escaped_alternative(self):
        british = "https://www.diki.pl/images-common/en/mp3/shared.mp3"
        american = "https://www.diki.pl/images-common/en-ame/mp3/shared.mp3"
        forms = [
            form("shared", urls=[american, british]),
            form("<script>unsafe</script>", dialect="AmE"),
        ]
        calls = []

        def audio(urls):
            calls.append(urls)
            return " [sound:shared.mp3]"

        grid = BeautifulSoup(render_forms(forms, audio), "html.parser")
        self.assertEqual(calls, [[british, american], [british, american]])
        self.assertEqual(len(grid.select("script")), 0)
        self.assertEqual(
            [word.get_text() for word in grid.select(".verb-form-variant")],
            ["shared [sound:shared.mp3]", "shared [sound:shared.mp3]", "<script>unsafe</script>"],
        )

    def test_unknown_labels_and_untrusted_urls_are_reported_without_guessing(self):
        soup = BeautifulSoup(
            '<div class="vf"><span class="foreignTermText">bad</span>'
            '<span class="foreignTermHeader">future mystery</span>'
            '<span class="foreignTermText">safe</span><span class="foreignTermHeader">past tense</span>'
            '<span data-audio-url="https://attacker.example/secret.mp3"></span></div>',
            "html.parser",
        )
        assert soup.div is not None
        forms, issues = parse_block(soup.div)
        self.assertEqual(forms, [form("safe")])
        self.assertIn("unknown_form_label", issues)
        self.assertIn("partial_tenses", issues)
        rendered = render_forms([form('<img src=x onerror="bad">')])
        self.assertIn("&lt;img src=x onerror=&quot;bad&quot;&gt;", rendered)
        self.assertIsNone(BeautifulSoup(rendered, "html.parser").select_one("img"))

    def test_simple_and_grid_layouts_hide_the_entire_section_initially(self):
        for forms in (
            [form("sought"), form("sought", "past participle")],
            [form("gnawed"), form("gnawed", "past participle"), form("gnawn", "past participle")],
        ):
            section = BeautifulSoup(render_forms(forms), "html.parser").select_one(
                "details.verb-forms-hint"
            )
            assert section is not None
            self.assertFalse(section.has_attr("open"))
            summary = section.select_one("summary")
            assert summary is not None
            self.assertEqual(summary.get_text(), "past forms")
            self.assertIsNotNone(section.select_one(".verb-forms-hint-content .verb-form-label"))
        self.assertEqual(render_forms([]), "")

    def test_form_players_use_local_media_without_anki_autoplay_tags(self):
        filename = "verb-" + "a" * 64 + ".mp3"
        markup = form_audio_html(filename)
        player = BeautifulSoup(markup, "html.parser")
        audio = player.select_one("audio")
        assert audio is not None
        self.assertEqual(audio.get("src"), filename)
        self.assertEqual(audio.get("preload"), "none")
        self.assertFalse(audio.has_attr("autoplay"))
        self.assertIsNotNone(player.select_one('button[type="button"].verb-form-play'))
        self.assertNotIn("[sound:", markup)
        for invalid in (
            "../../secret.mp3",
            "https://example.org/private.mp3",
            'verb-" onclick="bad.mp3',
            "word.mp3",
        ):
            with self.assertRaises(ValueError):
                form_audio_html(invalid)

    def test_form_dialect_is_not_used_as_recording_accent(self):
        soup = BeautifulSoup(
            '<div class="vf"><span class="foreignTermText">dove</span>'
            '<span class="foreignTermHeader">past tense (AmE)</span>'
            '<span class="recordingsAndTranscriptions"><span data-audio-url="/images-common/en/mp3/dove-v.mp3"></span></span></div>',
            "html.parser",
        )
        assert soup.div is not None
        forms, issues = parse_block(soup.div)
        self.assertEqual(forms[0]["dialect"], "AmE")
        self.assertIn("/en/", forms[0]["urls"][0])
        self.assertIn("form_dialect_recording_accent_differ", issues)

    def test_client_form_tampering_and_edited_translations_do_not_authorize_forms(self):
        draft = draft_for(0)
        draft["groups"][0][0]["source"]["forms"][0]["text"] = "forged"
        forms, _ = select_forms(draft["groups"], resolve_lookup(HTML, "weave").meanings)
        self.assertEqual(forms[0]["text"], "wove")
        draft["groups"][0][0]["value"] = "different meaning"
        forms, issues = select_forms(draft["groups"], resolve_lookup(HTML, "weave").meanings)
        self.assertEqual(forms, [])
        self.assertIn("edited_translation_has_no_confirmed_meaning", issues)

    def test_old_draft_sources_can_be_restored_without_losing_user_choices(self):
        old = draft_for(0)["groups"]
        for group in old:
            for item in group:
                item.pop("source", None)
        restored = restore_sources(old, resolve_lookup(HTML, "weave").meanings)
        self.assertTrue(restored[0][0]["selected"])
        self.assertIn("source", restored[0][0])
        self.assertNotIn("source", old[0][0])

    def test_templates_show_forms_wherever_english_is_present_and_keep_optional_image(self):
        base = {
            "fields": ["en_word", "audio_en", "pl_translation", "sentences"],
            "styling": {"css": "existing CSS"},
            "templates": {
                "Karta 1": {
                    "Front": "{{en_word}}<br>{{audio_en}}",
                    "Back": "{{FrontSide}}<hr>{{pl_translation}}",
                },
                "Karta 2": {"Front": "{{pl_translation}}", "Back": "{{en_word}}<br>{{audio_en}}"},
            },
        }
        definition = model_definition(base)
        self.assertTrue(definition["css"].startswith("existing CSS"))
        self.assertEqual(definition["inOrderFields"][-2:], ["verb_forms", "image"])
        for template in definition["cardTemplates"]:
            for side in ("Front", "Back"):
                if "{{en_word}}" in template[side]:
                    self.assertLess(
                        template[side].index("{{en_word}}"), template[side].index("{{audio_en}}")
                    )
                    self.assertLess(
                        template[side].index("{{audio_en}}"), template[side].index("{{verb_forms}}")
                    )
                    self.assertEqual(template[side].count("{{audio_en}}"), 1)
        self.assertIn("{{#image}}", definition["cardTemplates"][1]["Front"])


class VerbRemoteTests(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.clock = Clock()
        self.get = Mock(side_effect=lambda url, **kw: response(MP3 + url.encode()))
        self.server = DownloadService(
            Config(self.root / "server", TOKEN, require_mount=False, min_free_bytes=0),
            clock=self.clock,
            sleep=self.clock.sleep,
            get=self.get,
        )
        self.addCleanup(self.server.close)
        self.local = DikiResources(self.root / "local", offline=True)
        self.addCleanup(self.local.close)
        self.local._save("weave", "html", HTML.encode(), 200, html_source("weave"), True)
        self.adapter = ApiAdapter(TestClient(create_app(self.server, run_worker=False)))
        self.client = RemoteDownloads(URL, TOKEN, preserve_existing=True)
        self.client.session.mount(URL, self.adapter)
        self.addCleanup(self.client.close)

    def test_form_jobs_download_independently_use_british_first_and_survive_lost_ack(self):
        self.assertEqual(self.client.submit_verb_audio(["weave"], self.local)["queued"], 2)
        self.server.run_cycle()
        self.assertEqual(self.get.call_count, 2)
        self.assertTrue(all("/en/" in call.args[0] for call in self.get.call_args_list))
        self.adapter.fail_ack_once = True
        with self.assertRaises(RemoteError):
            self.client.pull(self.local)
        transferred = self.adapter.blob_bytes
        self.client.pull(self.local)
        self.assertEqual(self.adapter.blob_bytes, transferred)
        for plan in recording_plans(HTML, "weave"):
            cached = self.local.cached_form_audio(plan["urls"])
            self.assertIsNotNone(cached)
            assert cached is not None
            self.assertEqual(cached[1], MP3 + plan["urls"][0].encode())
        self.assertIsNone(self.local._cached("weave", "audio"))
        self.assertIsNone(self.local._cached("wove", "html"))
        self.assertEqual(self.client.submit_verb_audio(["weave"], self.local)["queued"], 0)
        self.assertTrue(
            all(
                row["state"] == "ready"
                for (_word, kind), row in self.local.snapshot().items()
                if kind == "audio"
            )
        )

    def test_form_backlog_promotes_to_buffer_without_duplicate_downloads(self):
        self.client.submit_verb_audio(["weave"], self.local, priority="source_backlog")
        self.client.submit_verb_audio(["weave"], self.local, priority="buffer")
        with self.server.resources.db() as db:
            rows = db.execute("SELECT priority FROM remote_jobs").fetchall()
        self.assertEqual([row[0] for row in rows], [0, 0])
        self.server.run_cycle()
        self.client.pull(self.local)
        self.assertEqual(self.get.call_count, 2)

    def test_missing_british_recording_falls_back_to_american(self):
        self.get.side_effect = lambda url, **kw: (
            response(b"missing", status=404) if url.endswith("/en/mp3/wove.mp3") else response(MP3)
        )
        self.client.submit_verb_audio(["weave"], self.local)
        self.server.run_cycle()
        self.client.pull(self.local)
        plan = next(p for p in recording_plans(HTML, "weave") if p["verbForm"]["text"] == "wove")
        row = self.local.metadata(audio_key(plan["urls"]), "audio")
        assert row is not None
        self.assertIn("/en-ame/", row["source"])

    def test_existing_source_recording_is_reused_without_a_second_download(self):
        plan = recording_plans(HTML, "weave")[0]
        self.local._save("known-pronunciation", "audio", MP3, 200, plan["urls"][0])
        result = self.client.submit_verb_audio(["weave"], self.local)
        self.assertEqual(result["queued"], 1)
        self.assertIsNotNone(self.local.cached_form_audio(plan["urls"]))
        self.server.run_cycle()
        self.client.pull(self.local)
        self.assertEqual(self.get.call_count, 1)

    def test_older_worker_does_not_stop_existing_note_html_coverage(self):
        words = self.root / "words"
        words.mkdir()
        (words / "main.txt").write_text("weave\n")
        self.client.status = lambda **kw: {"schedulingVersion": 1}
        preparation = RemotePreparation(
            self.local.root,
            lambda **kw: self.client,
            words_dir=words,
            inventory_loader=lambda: {"words": ["backlog"]},
        )
        preparation.reconcile(self.client, self.local)
        self.assertIn("Update the remote worker", preparation.status()["submissionError"])
        with self.server.resources.db() as db:
            self.assertIsNotNone(
                db.execute("SELECT 1 FROM remote_jobs WHERE word='backlog'").fetchone()
            )

    def test_missing_recordings_transfer_durable_negative_receipts(self):
        self.get.side_effect = lambda *args, **kw: response(b"missing", status=404)
        self.client.submit_verb_audio(["weave"], self.local)
        self.server.run_cycle()
        self.client.pull(self.local)
        for plan in recording_plans(HTML, "weave"):
            row = self.local.metadata(audio_key(plan["urls"]), "audio")
            assert row is not None
            self.assertEqual(row["state"], "no_audio")
        self.assertEqual(self.client.submit_verb_audio(["weave"], self.local)["queued"], 0)

    def test_changed_source_html_prevents_import_and_ack(self):
        self.client.submit_verb_audio(["weave"], self.local)
        self.server.run_cycle()
        self.local._save(
            "weave",
            "html",
            HTML.replace("wove.mp3", "other.mp3").encode(),
            200,
            html_source("weave"),
            True,
        )
        with self.assertRaisesRegex(RemoteError, "original local HTML"):
            self.client.pull(self.local)
        self.assertEqual(self.server.status()["jobs"], {"ready": 2})

    def test_plan_rejects_arbitrary_urls_and_wrong_local_provenance(self):
        plan = recording_plans(HTML, "weave")[0]
        bad = copy.deepcopy(plan)
        bad["urls"] = ["https://attacker.example/private.mp3"]
        with self.assertRaises(ValueError):
            validate_audio_plan(bad)
        bad = copy.deepcopy(plan)
        bad["verbForm"]["text"] = "unadvertised"
        with self.assertRaisesRegex(ValueError, "advertised"):
            validate_item_content(
                {
                    "word": audio_key(bad["urls"]),
                    "audioPlan": bad,
                    "audioState": "no_audio",
                    "resources": [],
                },
                {"html": HTML.encode()},
            )


class VerbAnki(RoutingAnki):
    def __init__(self):
        super().__init__()
        self.media = {}
        self.corrupt_media = False

    def model_schema(self, model):
        schema = super().model_schema(model)
        schema["fields"].append("verb_forms")
        return schema

    def store_media_file(self, filename, content):
        self.media[filename] = content
        return filename

    def invoke(self, action, **params) -> Any:
        if action == "retrieveMediaFile":
            return base64.b64encode(
                b"corrupt" if self.corrupt_media else self.media[params["filename"]]
            ).decode()
        return super().invoke(action, **params)


class VerbWorkflowTests(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / "words.txt").write_text("weave\nnext\n")
        self.resources = DikiResources(self.root / "cache", offline=True)
        self.addCleanup(self.resources.close)
        self.resources._save("weave", "html", HTML.encode(), 200, html_source("weave"), True)
        self.service: Any = FactoryService.__new__(FactoryService)
        self.service.diki = DikiApi(self.resources)
        self.service.anki = VerbAnki()
        self.service.notes = Mock()
        self.service.notes.get_note_id.return_value = None
        self.service.sessions = SessionStore(self.root / "app.sqlite3", self.root)
        self.service.routing = DeckRouting(self.service.sessions.path)
        self.service.completions = WordCompletion(
            self.service.sessions.path, self.root / "words.txt"
        )
        source = next(s for s in self.service.list_sessions() if s["source"] == "words.txt")
        self.session = self.service.sessions.get_session(source["id"])
        self.service.lookup_current(self.session["id"])

    def choose(self, *indices):
        session = self.service.sessions.get_session(self.session["id"])
        draft = session["draft"]
        for group in draft["groups"]:
            for item in group:
                item["selected"] = False
        for index in indices:
            draft["groups"][index][0]["selected"] = True
        self.service.update_current_draft(session["id"], draft)
        return self.service.sessions.get_session(session["id"])

    def seed_audio(self):
        for plan in recording_plans(HTML, "weave"):
            key = audio_key(plan["urls"])
            self.resources._save(key, "audio", MP3, 200, plan["urls"][0])

    def test_selection_changes_type_and_route_and_image_keeps_verb_type(self):
        self.choose(0)
        preview = self.service.preview_current(self.session["id"])
        self.assertEqual(preview["target"]["modelName"], MODEL)
        self.assertEqual(preview["target"]["deckName"], DECK)
        self.assertEqual(preview["fields"]["en_word"], "weave")
        session = self.choose(0)
        session["draft"]["selectedImage"] = {"id": "image"}
        self.assertEqual(self.service._card_target(session, session["draft"])["modelName"], MODEL)
        self.choose(1)
        self.assertEqual(
            self.service.preview_current(self.session["id"])["target"]["modelName"], NORMAL_MODEL
        )

    def test_conflicts_are_visible_logged_and_deduplicated(self):
        self.choose(0, 2)
        for _ in range(2):
            preview = self.service.preview_current(self.session["id"])
            self.assertIn("conflicting_selected_conjugations", preview["verbFormsIssues"])
        events = [
            json.loads(line)
            for line in (self.resources.root / "logs" / "diki-verb-forms.jsonl")
            .read_text()
            .splitlines()
        ]
        self.assertEqual(sum("conflicting_selected_conjugations" in e["issues"] for e in events), 1)

    def test_save_keeps_text_without_audio_and_consumes_only_current_source(self):
        self.choose(2)
        result = self.service.commit_current(self.session["id"], "create", [], None)
        note = self.service.anki.notes[result["noteId"]]
        self.assertEqual(note["modelName"], MODEL)
        self.assertEqual(
            content_text(note["fields"]["verb_forms"]["value"]),
            "past tense: weaved past participle: weaved",
        )
        self.assertEqual((self.root / "words.txt").read_text(), "next\n")

    def test_form_media_is_verified_and_retry_does_not_create_another_note(self):
        self.choose(0)
        self.seed_audio()
        self.service.anki.corrupt_media = True
        with self.assertRaisesRegex(ServiceError, "differs"):
            self.service.commit_current(self.session["id"], "create", [], None)
        self.assertEqual((self.root / "words.txt").read_text(), "weave\nnext\n")
        self.service.anki.corrupt_media = False
        result = self.service.commit_current(self.session["id"], "create", [], None)
        self.assertTrue(result["verified"])
        self.assertEqual(self.service.anki.add_calls, 1)
        self.assertEqual(len(self.service.anki.media), 2)
        value = self.service.anki.notes[result["noteId"]]["fields"]["verb_forms"]["value"]
        self.assertEqual(len(BeautifulSoup(value, "html.parser").select("audio")), 2)
        self.assertNotIn("[sound:", value)

    def test_preview_and_save_share_collapsed_manual_form_players(self):
        self.choose(0)
        self.seed_audio()
        preview = self.service.preview_current(self.session["id"])
        value = preview["fields"]["verb_forms"]
        section = BeautifulSoup(value, "html.parser").select_one("details.verb-forms-hint")
        assert section is not None
        self.assertFalse(section.has_attr("open"))
        self.assertEqual(len(section.select("audio")), 2)
        self.assertEqual(len(section.select("button.verb-form-play")), 2)
        self.assertNotIn("[sound:", value)
        self.assertEqual(preview["fields"]["audio_en"], "[sound:weave.mp3]")
        result = self.service.commit_current(self.session["id"], "create", [], None)
        self.assertEqual(
            self.service.anki.notes[result["noteId"]]["fields"]["verb_forms"]["value"], value
        )

    def test_additive_route_upgrade_preserves_existing_preferences(self):
        routing = self.service.routing
        decks = self.service.anki.deck_ids
        revision, config = routing.load(self.service.anki.profile, decks)
        config["global"].pop(MODEL)
        config["global"][NORMAL_MODEL] = {"deckId": 21, "deckName": "English::Other"}
        config["sources"] = {
            "words.txt": {NORMAL_MODEL: {"deckId": 22, "deckName": "English::Old"}}
        }
        with self.service.completions.connect() as db:
            db.execute("UPDATE deck_routing SET config_json=?", (json.dumps(config),))
        upgraded, config = routing.load(self.service.anki.profile, decks)
        self.assertEqual(upgraded, revision + 1)
        self.assertEqual(config["global"][NORMAL_MODEL]["deckId"], 21)
        self.assertEqual(config["sources"]["words.txt"][NORMAL_MODEL]["deckId"], 22)
        self.assertEqual(config["global"][MODEL]["deckId"], decks[DECK])

    def test_existing_verb_note_refreshes_in_place_and_moves_all_cards_to_route(self):
        anki = self.service.anki
        anki.add_note(
            "English::Old",
            MODEL,
            {
                "en_word": "weave",
                "pl_translation": "old",
                "audio_en": "",
                "verb_forms": "old forms",
                "image": "kept image",
            },
        )
        anki.cards[123] = [
            {"cardId": 1230, "deckName": "English::Old"},
            {"cardId": 1231, "deckName": "English::Reverse"},
        ]
        self.service.lookup_current(self.session["id"])
        self.choose(0)
        preview = self.service.preview_current(self.session["id"])
        self.assertEqual(preview["target"]["modelName"], MODEL)
        self.assertEqual(preview["fields"]["image"], "kept image")
        existing = self.service.existing_note(self.session["id"])
        image_diff = next(row for row in existing["fieldDiff"] if row["field"] == "image")
        self.assertEqual(image_diff["existing"], "kept image")
        self.assertEqual(image_diff["proposed"], "kept image")
        self.assertFalse(image_diff["changed"])
        result = self.service.commit_current(self.session["id"], "update", [], None)
        self.assertTrue(result["verified"])
        self.assertEqual(anki.add_calls, 1)
        self.assertEqual(anki.notes[123]["fields"]["image"]["value"], "kept image")
        self.assertEqual(anki.get_note_cards(123)[1]["deckName"], DECK)

    def test_existing_ordinary_note_is_not_converted_and_moves_to_its_route(self):
        anki = self.service.anki
        anki.add_note(
            "English::Old",
            NORMAL_MODEL,
            {"en_word": "weave", "pl_translation": "old", "audio_en": ""},
        )
        self.service.lookup_current(self.session["id"])
        self.choose(0)
        self.assertEqual(
            self.service.preview_current(self.session["id"])["target"]["modelName"], NORMAL_MODEL
        )
        self.service.commit_current(self.session["id"], "update", [], None)
        self.assertEqual(anki.notes[123]["modelName"], NORMAL_MODEL)
        self.assertNotIn("verb_forms", anki.notes[123]["fields"])
        self.assertEqual(anki.decks[123], "English::8#")

    def test_setup_is_idempotent_and_does_not_overwrite_an_existing_model(self):
        base = {
            "fields": ["en_word", "audio_en", "pl_translation", "sentences"],
            "templates": {
                "Karta 1": {"Front": "{{en_word}}", "Back": "{{FrontSide}}{{pl_translation}}"},
                "Karta 2": {"Front": "{{pl_translation}}", "Back": "{{en_word}}"},
            },
            "styling": {"css": "CSS"},
        }
        models = {NORMAL_MODEL: base}
        decks = {
            name: index for index, name in enumerate(self.service.anki.deck_ids, 10) if name != DECK
        }
        anki = Mock(last_error=None)
        writes = []

        def invoke(action, **params):
            if action == "getActiveProfile":
                return "Setup profile"
            if action == "modelNames":
                return list(models)
            if action == "deckNamesAndIds":
                return dict(decks)
            writes.append(action)
            if action == "createModel":
                models[MODEL] = {
                    "fields": params["inOrderFields"],
                    "styling": {"css": params["css"]},
                    "templates": {
                        t["Name"]: {k: v for k, v in t.items() if k != "Name"}
                        for t in params["cardTemplates"]
                    },
                }
                return models[MODEL]
            if action == "updateModelStyling":
                models[MODEL]["styling"]["css"] = params["model"]["css"]
                return None
            if action == "createDeck":
                decks[params["deck"]] = 999
                return 999
            raise AssertionError(action)

        anki.invoke.side_effect = invoke
        anki.model_schema.side_effect = lambda model: models.get(model)
        self.assertFalse(setup(anki, self.service.routing)["applied"])
        self.assertEqual(writes, [])
        setup(anki, self.service.routing, apply=True)
        setup(anki, self.service.routing, apply=True)
        self.assertEqual(writes, ["createModel", "createDeck"])
        models[MODEL]["styling"]["css"] = "owner CSS"
        self.assertTrue(setup(anki, self.service.routing)["updateStyling"])
        setup(anki, self.service.routing, apply=True)
        self.assertTrue(models[MODEL]["styling"]["css"].startswith("owner CSS"))
        self.assertIn(VERB_FORMS_HINT_CSS, models[MODEL]["styling"]["css"])
        self.assertFalse(setup(anki, self.service.routing)["updateStyling"])
        models[MODEL]["templates"]["Karta 1"]["Front"] = "owner edit"
        with self.assertRaisesRegex(ValueError, "differs"):
            setup(anki, self.service.routing, apply=True)
        self.assertEqual(models[MODEL]["templates"]["Karta 1"]["Front"], "owner edit")
