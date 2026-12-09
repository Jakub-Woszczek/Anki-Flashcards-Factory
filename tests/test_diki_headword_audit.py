import hashlib
import json
import sqlite3
import tempfile
from pathlib import Path
from unittest import TestCase

from backend.note_contracts import NOTE_TYPES
from tools.audit_diki_headwords import audit_headwords

HTML = b"""<div class="dictionaryEntity"><div class="hws"><span class="hw">take</span></div>
<ol class="foreignToNativeMeanings"><li><span class="hw">bra\xc4\x87</span></li></ol></div>"""
HTML_IRL = b"""<div class="dictionaryEntity"><div class="hws"><span class="hw">IRL</span></div>
<ol class="foreignToNativeMeanings"><li><span class="hw">w rzeczywisto\xc5\x9bci</span></li></ol></div>"""


class AuditAnki:
    def __init__(self):
        self.notes = {
            1: (NOTE_TYPES[0], "take"),
            2: (NOTE_TYPES[1], "took"),
            3: (NOTE_TYPES[2], "take"),
            4: (NOTE_TYPES[0], "IRL"),
        }
        self.last_error = None

    def invoke(self, action, **params):
        if action == "getActiveProfile":
            return "Test profile"
        if action == "findNotes":
            model = json.loads(params["query"][5:])
            return [
                note_id for note_id, (note_model, _) in self.notes.items() if note_model == model
            ]
        if action == "notesInfo":
            return [
                {
                    "noteId": note_id,
                    "modelName": self.notes[note_id][0],
                    "fields": {"en_word": {"value": self.notes[note_id][1]}},
                }
                for note_id in params["notes"]
            ]
        raise AssertionError(f"Unexpected AnkiConnect action: {action}")


class TestDikiHeadwordAudit(TestCase):
    def test_compares_stored_values_with_current_parser_without_writing_cache(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "html").mkdir()
            db_path = root / "index.sqlite3"
            word_hashes = {}
            html_by_word = {"take": HTML, "took": HTML, "irl": HTML_IRL}
            for word, content in html_by_word.items():
                word_hash = hashlib.sha256(word.encode()).hexdigest()
                word_hashes[word] = word_hash
                (root / "html" / f"{word_hash}.html").write_bytes(content)
            with sqlite3.connect(db_path) as db:
                db.execute("CREATE TABLE resources (word TEXT, kind TEXT, state TEXT, digest TEXT)")
                db.executemany(
                    "INSERT INTO resources VALUES (?, 'html', 'ready', ?)",
                    [
                        (word, hashlib.sha256(content).hexdigest())
                        for word, content in html_by_word.items()
                    ],
                )

            before = db_path.read_bytes()
            report = audit_headwords(AuditAnki(), root, sample_size=5)

            self.assertEqual(report["checked"], 4)
            self.assertEqual(report["genuine_headword"], 3)
            self.assertEqual(report["percent"], 75.0)
            self.assertEqual(report["categories"], {"genuine_headword": 3, "not_headword": 1})
            self.assertEqual(report["samples"][0]["parser_headword"], "take")
            self.assertEqual(db_path.read_bytes(), before)
