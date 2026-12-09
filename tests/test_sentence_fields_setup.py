from unittest import TestCase

from tools.sentence_fields_setup import MODEL_IMAGE, desired_templates


class TestSentenceFieldsSetup(TestCase):
    def test_normal_hint_is_wrapped_and_empty_sentence_has_no_spacing(self):
        templates = {
            "Karta 1": {
                "Front": '<div>{{en_word}}</div><br>\n<span style="font-size:15px;">{{hint:sentences}}</span>\n',
                "Back": "{{FrontSide}}<hr>{{pl_translation}}",
            }
        }
        updated = desired_templates("Basic [reverse+audio]", templates)
        self.assertIn("{{#sentences}}<br>", updated["Karta 1"]["Front"])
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
                "Back": "{{FrontSide}}<hr>{{en_word}}<br>{{audio_en}}",
            }
        }
        updated = desired_templates(MODEL_IMAGE, templates)
        self.assertNotIn("hint:sentences", updated["Karta 1"]["Front"])
        self.assertIn("{{#sentences}}", updated["Karta 1"]["Back"])
        self.assertIn("{{hint:sentences}}", updated["Karta 1"]["Back"])
        self.assertEqual(desired_templates(MODEL_IMAGE, updated), updated)
