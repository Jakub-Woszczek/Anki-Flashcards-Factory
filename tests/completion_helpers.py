import tempfile
from pathlib import Path
from typing import Any

from backend.storage import SessionStore
from backend.word_completion import WordCompletion


class IsolatedRouting:
    """Keep non-routing unit tests focused on their existing fake English deck."""

    def resolve(self, _anki, _source, model, override=None):
        return {
            "deckName": (override or {}).get("deckName") or "English",
            "modelName": model,
            "routingToken": "isolated-routing",
            "routingOrigin": "test fixture",
        }


def install_completion(test, service):
    directory = tempfile.TemporaryDirectory()
    test.addCleanup(directory.cleanup)
    root = Path(directory.name)
    words = root / "words.txt"
    words.write_text("streamline\ntake\n", encoding="utf-8")
    service.completions = WordCompletion(root / "test.sqlite3", words)
    service.routing = IsolatedRouting()


def install_source(service):
    service.sessions = SessionStore(
        service.completions.db_path, service.completions.words_path.parent
    )
    source = next(
        source for source in service.sessions.list_sessions() if source["source"] == "words.txt"
    )
    return service.sessions.get_session(source["id"])


class ReadBackAnki:
    note_id = 99
    call: tuple[Any, ...]

    def invoke(self, action, **_params) -> Any:
        assert action == "getActiveProfile"
        return "Test profile"

    def get_note(self, note_id):
        assert note_id == self.note_id
        return {
            "noteId": note_id,
            "modelName": self.call[1],
            "fields": {name: {"value": value} for name, value in self.call[2].items()},
            "tags": self.call[3] if len(self.call) > 3 else [],
        }

    def get_note_cards(self, _note_id):
        return [{"deckName": self.call[0]}]
