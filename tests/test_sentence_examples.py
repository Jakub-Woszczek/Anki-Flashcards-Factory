from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from backend.sentence_examples import selected_sentence_field
from external_apis.diki_api import DikiApi


class TestSentenceExamples(TestCase):
    def setUp(self):
        self.html = (Path(__file__).parent / "diki_cases" / "take.html").read_bytes()
        self.resources = Mock()
        self.resources._cached.return_value = self.html
        self.diki = DikiApi(self.resources)
        self.draft = {
            "lookupQuery": "take",
            "resolvedWord": "take",
            "groups": [
                [
                    {"original": "zabierać", "value": "zabierać", "selected": True},
                    {"original": "<br>", "value": "<br>", "selected": False, "isBreak": True},
                ],
                [
                    {"original": "przyjmować", "value": "przyjmować", "selected": True},
                ],
            ],
        }

    def test_examples_follow_the_selected_meaning_rows_and_match_approved_markup(self):
        value, issues = selected_sentence_field(self.diki, self.draft, "take")
        self.assertEqual(issues, [])
        self.assertIn("<b>Take</b> my hand", value)
        self.assertIn("<b>take</b> the job", value)
        self.assertIn("zabierać", value)
        self.assertIn("przyjmować", value)
        self.assertEqual(value.count("<div><b style="), 2)
        self.assertNotIn("I'll take the dog", value)

    def test_unavailable_source_returns_empty_and_records_a_structural_issue(self):
        self.resources._cached.return_value = None
        with patch("backend.sentence_examples.record_issues") as record:
            value, issues = selected_sentence_field(self.diki, self.draft, "take")
        self.assertEqual(value, "")
        self.assertEqual(issues, ["source_html_unavailable"])
        record.assert_called_once()

    def test_edited_translation_is_skipped_and_logged(self):
        self.draft["groups"][0][0]["value"] = "custom wording"
        with patch("backend.sentence_examples.record_issues") as record:
            value, issues = selected_sentence_field(self.diki, self.draft, "take")
        self.assertNotIn("custom wording", value)
        self.assertEqual(issues, ["edited_selected_translation"])
        record.assert_called_once()

    def test_no_selected_example_produces_an_empty_field(self):
        self.draft["groups"][0][0]["selected"] = False
        self.draft["groups"][1][0]["selected"] = False
        value, issues = selected_sentence_field(self.diki, self.draft, "take")
        self.assertEqual(value, "")
        self.assertEqual(issues, [])
