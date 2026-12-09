from unittest import TestCase

from external_apis.diki_sentence_examples import render_candidate, unbolded_english_rows
from tools.audit_sentence_coverage import (
    _resolve_selected_rows,
    _select_translations,
)


class TestSentenceCoverageAudit(TestCase):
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
