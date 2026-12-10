from unittest import TestCase

from tools.sentence_fields_setup import MODEL_IMAGE, desired_styling, desired_templates


class TestSentenceFieldsSetup(TestCase):
    def test_normal_hint_is_wrapped_and_empty_sentence_has_no_spacing(self):
        templates = {
            "Karta 1": {
                "Front": '<div>{{en_word}}</div><br>\n<span style="font-size:15px;">{{hint:sentences}}</span>\n',
                "Back": "{{FrontSide}}<hr>{{pl_translation}}",
            }
        }
        updated = desired_templates("Basic [reverse+audio]", templates)
        self.assertIn(
            '{{#sentences}}<br>\n<div class="diki-sentence-hint">', updated["Karta 1"]["Front"]
        )
        self.assertIn("{{/sentences}}", updated["Karta 1"]["Front"])
        self.assertEqual(updated["Karta 1"]["Back"], templates["Karta 1"]["Back"])
        self.assertEqual(
            desired_templates("Basic [reverse+audio]", updated),
            updated,
        )

    def test_image_hint_is_added_to_answer_side_only_and_is_idempotent(self):
        templates = {
            "Karta 1": {
                "Front": "{{image}}<br>{{pl_translation}}",
                "Back": (
                    "{{FrontSide}}<hr>{{en_word}}<br>{{audio_en}}\n"
                    '{{#sentences}}<br>\n<span style="font-size:15px;">{{hint:sentences}}</span>\n{{/sentences}}'
                ),
            }
        }
        updated = desired_templates(MODEL_IMAGE, templates)
        self.assertNotIn("hint:sentences", updated["Karta 1"]["Front"])
        self.assertEqual(updated["Karta 1"]["Back"].count("{{#sentences}}"), 1)
        self.assertIn(
            '<div class="diki-sentence-hint"><span style="font-size:15px;">{{hint:sentences}}</span></div>',
            updated["Karta 1"]["Back"],
        )
        self.assertEqual(desired_templates(MODEL_IMAGE, updated), updated)

    def test_missing_image_hint_starts_with_the_theme_scope(self):
        templates = {"Karta 1": {"Front": "{{image}}", "Back": "{{en_word}}"}}
        updated = desired_templates(MODEL_IMAGE, templates)
        self.assertIn(
            '{{#sentences}}<br>\n<div class="diki-sentence-hint">', updated["Karta 1"]["Back"]
        )

    def test_theme_rules_are_appended_without_replacing_existing_css(self):
        original = ".card { color: black; }\n"
        styled = desired_styling(original)
        self.assertTrue(styled.startswith(original))
        self.assertIn(".nightMode .diki-sentence-hint", styled)
        self.assertIn(".night_mode .diki-sentence-hint", styled)
        self.assertIn("var(--diki-sentence-polish, inherit) !important", styled)
        self.assertEqual(desired_styling(styled), styled)
