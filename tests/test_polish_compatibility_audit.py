from unittest import TestCase

from tools.audit_polish_compatibility import compare_translation_field


class TestPolishCompatibilityAudit(TestCase):
    def test_exact_translations_match_after_html_and_whitespace_normalization(self):
        result = compare_translation_field(
            "&oacute;wka, <i>rozjemca</i><br> w rzeczywistości ",
            ["ówka", "rozjemca", "w rzeczywistości"],
        )

        self.assertEqual(result["category"], "complete_match")
        self.assertEqual(result["matched"], ["ówka", "rozjemca", "w rzeczywistości"])

    def test_supports_commas_inside_a_diki_translation_and_flags_ambiguous_splits(self):
        result = compare_translation_field("x, y", ["x, y", "x", "y"])

        self.assertEqual(result["category"], "ambiguous_match")
        self.assertTrue(result["ambiguous"])

    def test_reports_partial_and_unmatched_fields(self):
        partial = compare_translation_field("smoczek, custom", ["smoczek", "rozjemca"])
        unmatched = compare_translation_field("custom", ["smoczek", "rozjemca"])

        self.assertEqual(partial["category"], "partial_match")
        self.assertEqual(partial["matched"], ["smoczek"])
        self.assertEqual(unmatched["category"], "no_match")
