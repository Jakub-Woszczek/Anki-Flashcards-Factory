import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from backend.note_contracts import NOTE_TYPES
from external_apis.diki_sentence_examples import render_candidate, unbolded_english_rows
from tools.audit_sentence_coverage import (
    _resolve_selected_rows,
    _select_translations,
    audit_sentence_coverage,
    compare_sentence_field,
)


class TestSentenceCoverageAudit(TestCase):
    def test_sentence_compatibility_checks_populated_fields_only(self):
        rendered = '<div style="font-size:66.666%;">example</div>'
        self.assertEqual(compare_sentence_field(rendered, rendered), "match")
        self.assertEqual(compare_sentence_field("", rendered), "skipped_empty")
        self.assertEqual(compare_sentence_field(" "), "skipped_empty")
        self.assertEqual(compare_sentence_field(rendered, ""), "mismatch")
        self.assertEqual(compare_sentence_field(rendered), "unverifiable")

    def test_sentence_compatibility_ignores_entities_and_decorative_markup(self):
        stored = (
            '<div style="font-size:66.666%;"><b>przykład</b><br/>'
            '<span style="color:#a9bfe0;">Lombardi&#x27;s &quot;<strong>specialties</strong>&quot;.'
            "</span><br><i>Przykład.</i></div>\n"
        )
        rendered = """<div><b>przykład</b><br>Lombardi's "<b>specialties</b>".<br>Przykład.</div>"""
        self.assertEqual(compare_sentence_field(stored, rendered), "match")

    def test_sentence_compatibility_detects_changes_in_text_structure_and_bold(self):
        first_row = "<div><b>brać</b><br><b>Take</b> my hand.<br>Weź mnie za rękę.</div>"
        second_row = "<div><b>przyjmować</b><br>I will <b>take</b> the job.</div>"
        rendered = f"<div>{first_row}<br>{second_row}</div>"
        changes = (
            rendered.replace("rękę.", "rękę!"),
            rendered.replace("<b>Take</b>", "Take"),
            rendered.replace("<b>Take</b>", '<b style="font-weight:normal">Take</b>'),
            rendered.replace("hand.<br>", "hand. "),
            f"<div>{second_row}<br>{first_row}</div>",
        )
        for stored in changes:
            with self.subTest(stored=stored):
                self.assertEqual(compare_sentence_field(stored, rendered), "mismatch")

    def test_audit_excludes_test_only_notes_and_keeps_empty_fields_in_coverage(self):
        model = NOTE_TYPES[0]
        stored = (
            "<div><div><b>zabierać</b><br><b>&#84;ake</b> my hand and say that you love me."
            "<br>Weź mnie za rękę i powiedz, że mnie kochasz.</div></div>"
        )
        notes = [
            {
                "noteId": note_id,
                "modelName": model,
                "cards": cards,
                "fields": {
                    "en_word": {"value": word},
                    "pl_translation": {"value": "zabierać"},
                    "sentences": {"value": sentences},
                },
            }
            for note_id, cards, word, sentences in [
                (1, [11, 12], "take", "Test example"),
                (2, [13, 14], "take", ""),
                (3, [15], "unknown", "Saved example"),
                (4, [16], "unknown", ""),
                (5, [17], "take", stored),
            ]
        ]
        responses = {
            "getActiveProfile": "Test profile",
            "findCards": [11, 12, 13],
            "notesInfo": notes,
        }

        def invoke(action, **params):
            if action == "findNotes":
                return (
                    [note["noteId"] for note in notes]
                    if params["query"] == "note:" + json.dumps(model)
                    else []
                )
            return responses[action]

        api = Mock()
        api.invoke.side_effect = invoke
        api.model_schema.return_value = {"fields": ["en_word", "pl_translation", "sentences"]}
        source = (Path(__file__).parent / "diki_cases" / "take.html").read_bytes()
        with (
            patch("tools.audit_sentence_coverage._read_only_db"),
            patch(
                "tools.audit_sentence_coverage._cached_html",
                side_effect=lambda root, word, db: [source] if word == "take" else [],
            ),
        ):
            report = audit_sentence_coverage(api, Path("."))

        api.invoke.assert_any_call("findCards", query='deck:"English::test"')
        self.assertEqual(report["notesSkippedTestDeck"], 1)
        self.assertEqual(report["notesChecked"], 4)
        self.assertEqual(report["notesWithSentenceCandidates"], 2)
        self.assertEqual(
            report["sentenceFieldCompatibility"],
            {"match": 1, "skipped_empty": 2, "unverifiable": 1},
        )
        self.assertEqual([detail["noteId"] for detail in report["details"]], [2, 3, 4, 5])
        self.assertIn("<b>Take</b>", report["details"][0]["candidateHtml"])
        self.assertIs(report["details"][-1]["sentenceHtmlExactMatch"], False)

    def test_sentence_quotes_remain_literal_and_text_is_escaped_even_when_bolded(self):
        meaning = {
            "examples": [
                {
                    "english": """Lombardi's offers "specialties" & <more>.""",
                    "polish": """Lombardi's oferuje "specjały" & <więcej>.""",
                }
            ],
        }
        rendered = render_candidate("specialty", [(meaning, ["'specjalność' & <inne>"])])
        self.assertIn("'specjalność' &amp; &lt;inne&gt;", rendered)
        self.assertIn("""Lombardi's offers "<b>specialties</b>" &amp; &lt;more&gt;.""", rendered)
        self.assertIn("""Lombardi's oferuje "specjały" &amp; &lt;więcej&gt;.""", rendered)

    def test_selects_exact_saved_values_and_attaches_one_example_per_row(self):
        meanings = [
            {
                "translations": ["brać", "zabierać"],
                "examples": [
                    {
                        "english": "Take my hand and say that you love me.",
                        "polish": "Weź mnie za rękę i powiedz, że mnie kochasz.",
                    },
                    {"english": "A later example", "polish": "Późniejszy przykład."},
                ],
            },
            {
                "translations": ["przyjmować"],
                "examples": [
                    {
                        "english": "I decided to take the job.",
                        "polish": "Zdecydowałem się wziąć tę pracę.",
                    }
                ],
            },
        ]
        selected, error = _select_translations("zabierać<br>przyjmować", meanings)
        self.assertIsNone(error)
        rows, fallback = _resolve_selected_rows(selected, meanings)
        self.assertEqual(fallback, [])
        html = render_candidate("take", rows)
        self.assertEqual(html.count("<div><b style="), 2)
        self.assertEqual(html.count("<b>Take</b>"), 1)
        self.assertEqual(html.count("<b>take</b>"), 1)
        self.assertIn("font-size:66.666%;", html)
        self.assertIn("color:#a9c9ad", html)
        self.assertIn("color:#a9bfe0", html)
        self.assertIn("color:#ffffff", html)
        self.assertNotIn("A later example", html)
        self.assertEqual(unbolded_english_rows(html), 0)

    def test_empty_or_unavailable_examples_render_no_field_or_toggle_content(self):
        self.assertEqual(render_candidate("take", []), "")
        rows = [({"translations": ["brak"], "examples": []}, ["brak"])]
        self.assertEqual(render_candidate("take", rows), "")

    def test_headword_absent_from_example_is_detected_for_review(self):
        rows = [
            (
                {
                    "translations": ["brać"],
                    "examples": [{"english": "I went to work.", "polish": "Poszedłem do pracy."}],
                },
                ["brać"],
            )
        ]
        html = render_candidate("go", rows)
        self.assertEqual(unbolded_english_rows(html), 1)

    def test_duplicate_translation_uses_first_diki_row_as_decided(self):
        meanings = [
            {"translations": ["zabierać"], "examples": [{"english": "Take it.", "polish": ""}]},
            {"translations": ["zabierać"], "examples": [{"english": "Take a seat.", "polish": ""}]},
        ]
        rows, fallback = _resolve_selected_rows(["zabierać"], meanings)
        self.assertEqual(rows, [(meanings[0], ["zabierać"])])
        self.assertEqual(fallback, ["zabierać"])

    def test_regular_inflections_and_diki_alternate_headwords_are_bolded(self):
        examples = [
            ("bob", "The float started bobbing.", ()),
            ("branch", "This tree has curling branches.", ()),
            (
                "intersection",
                "Continue at the next junction.",
                ({"word": "junction", "caseSensitive": False},),
            ),
            ("influenza", "I've got the flu.", ({"word": "flu", "caseSensitive": False},)),
            ("cozy", "The house was cosy.", ({"word": "cosy", "caseSensitive": False},)),
        ]
        for word, sentence, alternatives in examples:
            with self.subTest(word=word):
                rows = [
                    (
                        {"translations": ["x"], "examples": [{"english": sentence, "polish": ""}]},
                        ["x"],
                    )
                ]
                rendered = render_candidate(word, rows, alternatives)
                self.assertEqual(unbolded_english_rows(rendered), 0)
                self.assertIn("<b>", rendered)

    def test_headword_priority_prefers_primary_before_alternate(self):
        rows = [
            (
                {
                    "translations": ["x"],
                    "examples": [
                        {"english": "The flu is sometimes called influenza.", "polish": ""}
                    ],
                },
                ["x"],
            )
        ]
        rendered = render_candidate(
            "influenza",
            rows,
            [
                {"word": "flu", "caseSensitive": False},
                {"word": "influenza", "caseSensitive": False},
            ],
        )
        self.assertIn("<b>influenza</b>", rendered)
        self.assertNotIn("<b>flu</b>", rendered)

    def test_phrase_inflection_changes_verb_and_keeps_particle_fixed(self):
        examples = [
            ("close in", "The wolves were closing in on us.", "closing"),
            ("close something off", "The garden is closed off by a wall.", "closed"),
            ("cross somebody's mind", "This has never crossed your mind.", "crossed"),
        ]
        for word, sentence, inflected in examples:
            with self.subTest(word=word):
                rows = [
                    (
                        {"translations": ["x"], "examples": [{"english": sentence, "polish": ""}]},
                        ["x"],
                    )
                ]
                rendered = render_candidate(word, rows)
                self.assertEqual(unbolded_english_rows(rendered), 0)
                self.assertIn(f"<b>{inflected}</b>", rendered)
        # The fixed particle remains `in`; it is never inflected to `ining`.
        wrong_particle = [
            (
                {
                    "translations": ["x"],
                    "examples": [{"english": "The wolves were closing ining.", "polish": ""}],
                },
                ["x"],
            )
        ]
        self.assertEqual(unbolded_english_rows(render_candidate("close in", wrong_particle)), 1)

    def test_of_phrase_pluralizes_first_noun_only(self):
        valid = [
            (
                {
                    "translations": ["x"],
                    "examples": [{"english": "He has nuggets of wisdom.", "polish": ""}],
                },
                ["x"],
            )
        ]
        invalid = [
            (
                {
                    "translations": ["x"],
                    "examples": [{"english": "He has a nugget of wisdoms.", "polish": ""}],
                },
                ["x"],
            )
        ]
        self.assertEqual(unbolded_english_rows(render_candidate("nugget of wisdom", valid)), 0)
        self.assertEqual(unbolded_english_rows(render_candidate("nugget of wisdom", invalid)), 1)

    def test_unmatched_custom_translation_is_not_guessed(self):
        meanings = [{"translations": ["brać"], "examples": []}]
        selected, error = _select_translations("wziąć", meanings)
        self.assertEqual(selected, [])
        self.assertEqual(error, "unmatched_translation")
