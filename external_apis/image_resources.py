"""Durable optional image candidates/assets, phone-size normalization, and usage events."""

import hashlib
import html
import io
import json
import re
import sqlite3
import threading
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from PIL import Image, ImageOps, UnidentifiedImageError

from backend.settings import image_cache_directory
from external_apis.diki_images import vocabulary_image_url
from external_apis.diki_resources import ResourceError, file_lock
from external_apis.image_llama import prepare_image_query
from external_apis.image_quota import QuotaStop
from external_apis.image_sources import ImageError, ImageSources

IMAGE_MODEL = "Basic [reverse+audio+image]"
IMAGE_MAPPING = {
    "englishField": "en_word",
    "translationField": "pl_translation",
    "audioField": "audio_en",
    "imageField": "image",
}


def normalize_image(content: bytes) -> tuple[bytes, str, int, int]:
    if not content or len(content) > 10 * 1024 * 1024:
        raise ImageError("Image is empty or exceeds 10 MiB")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as source:
                if source.format not in {"JPEG", "PNG", "WEBP", "GIF"}:
                    raise ImageError("Unsupported image format")
                if source.width * source.height > 24_000_000:
                    raise ImageError("Source image exceeds 24 megapixels")
                source.seek(0)
                picture = ImageOps.exif_transpose(source)
                picture.thumbnail((800, 800), Image.Resampling.LANCZOS)
                transparent = picture.mode in {"RGBA", "LA"} or "transparency" in picture.info
                picture = picture.convert("RGBA" if transparent else "RGB")
                picture.info.clear()
                output = io.BytesIO()
                picture.save(
                    output,
                    format="PNG" if transparent else "JPEG",
                    **({"optimize": True} if transparent else {"quality": 82, "optimize": True}),
                )
                return (
                    output.getvalue(),
                    "png" if transparent else "jpg",
                    picture.width,
                    picture.height,
                )
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as error:
        raise ImageError(f"Cannot decode image ({type(error).__name__})") from None


class ImageResources:
    def __init__(
        self, *, root: Path | None = None, sources=None, diki_get=None, llama=None, track_usage=True
    ):
        self.root = image_cache_directory() if root is None else root
        for folder in (self.root, self.root / "assets", self.root / "locks"):
            folder.mkdir(parents=True, exist_ok=True)
        self.sources = sources or ImageSources(self.root / "search")
        self.diki_get = diki_get
        self.llama = llama or prepare_image_query
        self._guard = threading.Lock()
        self._jobs: set[str] = set()
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="image-candidate")
        self._closed = threading.Event()
        self._wake = threading.Event()
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS candidates (
                    id TEXT PRIMARY KEY, word TEXT NOT NULL, metadata TEXT NOT NULL,
                    state TEXT NOT NULL, asset TEXT, error TEXT
                );
                CREATE TABLE IF NOT EXISTS assets (
                    id TEXT PRIMARY KEY, extension TEXT NOT NULL, width INTEGER NOT NULL,
                    height INTEGER NOT NULL, size INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS queries (
                    id TEXT PRIMARY KEY, word TEXT NOT NULL, context TEXT NOT NULL,
                    query TEXT NOT NULL, created REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS usage_events (
                    id TEXT PRIMARY KEY, candidate TEXT NOT NULL, state TEXT NOT NULL,
                    retry_at REAL NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS diki_missing (
                    goal TEXT PRIMARY KEY
                );
            """)
        self._tracker = None
        if track_usage:
            self._tracker = threading.Thread(
                target=self._track_loop, daemon=True, name="image-usage"
            )
            self._tracker.start()

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.root / "index.sqlite3", timeout=30)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA synchronous=EXTRA")
            db.execute("PRAGMA fullfsync=ON")
            with db:
                yield db
        finally:
            db.close()

    def close(self):
        self._closed.set()
        self._wake.set()
        if self._tracker is not None:
            self._tracker.join(timeout=35)
        self._pool.shutdown(wait=True, cancel_futures=True)
        self.sources.close()

    def register(self, word: str, query: str, item: dict) -> str:
        item = dict(item)
        for key in ("sourceUrl", "creatorUrl"):
            value = item.get(key, "")
            parts = urlsplit(value)
            if value and (
                parts.scheme != "https"
                or parts.netloc
                not in {
                    "www.diki.pl",
                    "unsplash.com",
                    "www.unsplash.com",
                    "pixabay.com",
                    "www.pixabay.com",
                }
            ):
                raise ImageError("Unexpected image credit/source URL")
        identifier = hashlib.sha256(
            json.dumps(
                [
                    word,
                    query,
                    item["provider"],
                    item["providerId"],
                ],
                ensure_ascii=False,
            ).encode()
        ).hexdigest()
        with self.db() as db:
            reusable = db.execute(
                """SELECT asset FROM candidates WHERE asset IS NOT NULL
                AND json_extract(metadata,'$.provider')=?
                AND json_extract(metadata,'$.providerId')=? LIMIT 1""",
                (item["provider"], item["providerId"]),
            ).fetchone()
            asset = reusable["asset"] if reusable else None
            db.execute(
                """INSERT INTO candidates(id,word,metadata,state,asset) VALUES (?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET metadata=excluded.metadata""",
                (
                    identifier,
                    word,
                    json.dumps(item, ensure_ascii=False),
                    "ready" if asset else "pending" if item["provider"] == "diki" else "available",
                    asset,
                ),
            )
        return identifier

    def candidate(self, identifier: str, word: str | None = None) -> dict:
        if not isinstance(identifier, str) or not re.fullmatch(r"[a-f0-9]{64}", identifier):
            raise ImageError("Invalid image candidate identifier")
        with self.db() as db:
            row = db.execute("SELECT * FROM candidates WHERE id=?", (identifier,)).fetchone()
        if row is None or (word is not None and row["word"] != word):
            raise ImageError("That image does not belong to the current word")
        return {**dict(row), "metadata": json.loads(row["metadata"])}

    def public(self, identifier: str) -> dict:
        row = self.candidate(identifier)
        metadata = row["metadata"]
        result = {
            "id": identifier,
            "provider": metadata["provider"],
            "title": metadata.get("title", ""),
            "sourceUrl": metadata["sourceUrl"],
            "creator": metadata.get("creator", ""),
            "creatorUrl": metadata.get("creatorUrl", ""),
            "state": row["state"],
            "error": row["error"],
            "previewUrl": metadata.get("previewUrl") if metadata["provider"] != "diki" else None,
        }
        if row["asset"]:
            asset = self.asset(row["asset"])
            result.update(
                assetId=asset["id"],
                width=asset["width"],
                height=asset["height"],
                previewUrl=f"/backend/images/assets/{asset['id']}.{asset['extension']}",
            )
        return result

    def diki_candidates(self, word: str, urls: list[str], *, retry: bool = False) -> list[dict]:
        identifiers = []
        for url in urls:
            if vocabulary_image_url(url) != url:
                continue
            identifier = self.register_diki(word, url)
            identifiers.append(identifier)
            row = self.candidate(identifier)
            if row["state"] in (
                {"pending", "loading", "error"} if retry else {"pending", "loading"}
            ):
                with self._guard:
                    if identifier not in self._jobs and not self._closed.is_set():
                        self._jobs.add(identifier)
                        self._pool.submit(self._prepare_background, identifier, word)
        return [self.public(identifier) for identifier in identifiers]

    def register_diki(self, word: str, url: str) -> str:
        if vocabulary_image_url(url) != url:
            raise ImageError("Invalid Diki vocabulary-image URL")
        return self.register(
            word,
            "diki",
            {
                "provider": "diki",
                "providerId": url,
                "title": "Diki vocabulary picture",
                "downloadUrl": url,
                "sourceUrl": "https://www.diki.pl/slownik-angielskiego?" + urlencode({"q": word}),
                "creator": "Diki",
                "creatorUrl": "https://www.diki.pl/",
            },
        )

    @staticmethod
    def _diki_goal(plan: dict) -> str:
        return hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()

    def diki_prepared(self, plan: dict, *, require_asset=False) -> bool:
        identifier = self.register_diki(plan["query"], plan["url"])
        row = self.candidate(identifier)
        if row["asset"]:
            try:
                self.asset_bytes(row["asset"])
                return True
            except (ImageError, OSError):
                pass
        if require_asset:
            return False
        with self.db() as db:
            return (
                db.execute(
                    "SELECT 1 FROM diki_missing WHERE goal=?", (self._diki_goal(plan),)
                ).fetchone()
                is not None
            )

    def import_diki(self, plan: dict, content: bytes | None):
        """Commit remote bytes (or an HTML-bound missing receipt) before its ACK."""
        identifier = self.register_diki(plan["query"], plan["url"])
        with file_lock(self.root / "locks" / f"{identifier}.lock"):
            row = self.candidate(identifier)
            if row["asset"]:
                try:
                    self.asset_bytes(row["asset"])
                    return
                except (ImageError, OSError):
                    pass
            if content is None:
                with self.db() as db:
                    db.execute(
                        "INSERT OR IGNORE INTO diki_missing VALUES (?)", (self._diki_goal(plan),)
                    )
                    db.execute(
                        "UPDATE candidates SET asset=NULL,state='error',error=? WHERE id=?",
                        ("The advertised Diki image is unavailable", identifier),
                    )
            else:
                self._store_asset(identifier, content)

    def _store_asset(self, identifier: str, content: bytes):
        from external_apis.diki_remote import atomic_file

        content, extension, width, height = normalize_image(content)
        digest = hashlib.sha256(content).hexdigest()
        atomic_file(self.root / "assets" / f"{digest}.{extension}", content)
        with self.db() as db:
            db.execute(
                "INSERT OR IGNORE INTO assets VALUES (?,?,?,?,?)",
                (digest, extension, width, height, len(content)),
            )
            db.execute(
                "UPDATE candidates SET asset=?,state='ready',error=NULL WHERE id=?",
                (digest, identifier),
            )

    def _prepare_background(self, identifier: str, word: str):
        try:
            self.ensure(identifier, word)
        except (ImageError, ResourceError, OSError, sqlite3.Error):
            pass  # The candidate retains its own error; translations remain available.
        finally:
            with self._guard:
                self._jobs.discard(identifier)

    def search(
        self,
        word: str,
        provider: str,
        *,
        query_id: str | None = None,
        meanings: list[list[str]] | None = None,
    ) -> dict:
        query = word
        if query_id:
            with self.db() as db:
                row = db.execute("SELECT * FROM queries WHERE id=?", (query_id,)).fetchone()
            if (
                row is None
                or row["word"] != word
                or row["context"] != json.dumps(meanings or [], ensure_ascii=False)
            ):
                raise ImageError(
                    "Generate a query for the current word and selected meanings first"
                )
            query = row["query"]
        try:
            response = self.sources.search(provider, query)
        except (KeyError, TypeError, ValueError) as error:
            raise ImageError(f"{provider} returned invalid image metadata") from error
        identifiers = [self.register(word, query, item) for item in response["images"]]
        return {
            "provider": provider,
            "query": query,
            "cached": response["cached"],
            "candidates": [self.public(identifier) for identifier in identifiers],
        }

    def prepare_query(self, word: str, meanings: list[list[str]]) -> dict:
        context = json.dumps(meanings, ensure_ascii=False)
        identifier = hashlib.sha256((word + "\0" + context + "\0llama-v1").encode()).hexdigest()
        with file_lock(self.root / "locks" / f"query-{identifier}.lock"):
            with self.db() as db:
                row = db.execute("SELECT query FROM queries WHERE id=?", (identifier,)).fetchone()
            if row:
                return {"id": identifier, "query": row["query"]}
            query = self.llama(word, meanings)
            with self.db() as db:
                db.execute(
                    "INSERT INTO queries VALUES (?,?,?,?,?)",
                    (identifier, word, context, query, time.time()),
                )
        return {"id": identifier, "query": query}

    def ensure(self, identifier: str, word: str) -> dict:
        self.candidate(identifier, word)
        with file_lock(self.root / "locks" / f"{identifier}.lock"):
            row = self.candidate(identifier, word)
            if row["asset"]:
                try:
                    self.asset_bytes(row["asset"])
                    return self.public(identifier)
                except (ImageError, OSError):
                    with self.db() as db:
                        db.execute("UPDATE candidates SET asset=NULL WHERE id=?", (identifier,))
            with self.db() as db:
                db.execute(
                    "UPDATE candidates SET state='loading',error=NULL WHERE id=?", (identifier,)
                )
            try:
                metadata = row["metadata"]
                if metadata["provider"] == "diki":
                    if self.diki_get is None:
                        raise ImageError("Diki image downloads are unavailable")
                    content = self.diki_get(metadata["downloadUrl"])
                else:
                    content = self.sources.download(metadata["provider"], metadata["downloadUrl"])
                self._store_asset(identifier, content)
            except (ImageError, ResourceError, OSError, ValueError) as error:
                with self.db() as db:
                    db.execute(
                        "UPDATE candidates SET state='error',error=? WHERE id=?",
                        (str(error), identifier),
                    )
                raise ImageError(str(error)) from error
        return self.public(identifier)

    def asset(self, identifier: str) -> dict:
        with self.db() as db:
            row = db.execute("SELECT * FROM assets WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise ImageError("Selected image asset is unavailable; select it again or remove it")
        return dict(row)

    def asset_path(self, name: str) -> Path:
        if not re.fullmatch(r"[a-f0-9]{64}\.(jpg|png)", name):
            raise ImageError("Invalid image asset name")
        identifier, extension = name.split(".")
        if self.asset(identifier)["extension"] != extension:
            raise ImageError("Image extension does not match its asset")
        path = self.root / "assets" / name
        if (
            not path.is_file()
            or path.is_symlink()
            or not path.resolve().is_relative_to(self.root.resolve())
        ):
            raise ImageError("Image asset is missing")
        return path

    def asset_bytes(self, identifier: str) -> bytes:
        asset = self.asset(identifier)
        content = self.asset_path(f"{identifier}.{asset['extension']}").read_bytes()
        if len(content) != asset["size"] or hashlib.sha256(content).hexdigest() != identifier:
            raise ImageError(
                "Cached image failed its integrity check; select another image or remove it"
            )
        return content

    def selected(self, selection: dict, word: str) -> dict:
        row = self.candidate(selection.get("id", ""), word)
        if not row["asset"] or row["asset"] != selection.get("assetId"):
            raise ImageError("The selected image has no verified local asset")
        self.asset_bytes(row["asset"])
        return self.public(row["id"])

    def media(self, selection: dict, word: str) -> tuple[str, bytes]:
        selected = self.selected(selection, word)
        asset = self.asset(selected["assetId"])
        return f"af-image-{asset['id']}.{asset['extension']}", self.asset_bytes(asset["id"])

    def media_html(self, selection: dict, word: str, filename: str | None = None) -> str:
        selected = self.selected(selection, word)
        filename = filename or self.media(selection, word)[0]
        image_tag = (
            f'<img src="{html.escape(filename, quote=True)}" style="max-width:100%;height:auto;">'
        )
        if selected["provider"] == "diki":
            return image_tag
        source = html.escape(selected["sourceUrl"], quote=True)
        creator_url = html.escape(selected.get("creatorUrl") or selected["sourceUrl"], quote=True)
        creator = html.escape(selected.get("creator") or selected["provider"])
        provider = html.escape(selected["provider"].title())
        return (
            image_tag + f'<div style="font-size:10px"><a href="{creator_url}">{creator}</a>'
            f' / <a href="{source}">{provider}</a></div>'
        )

    def media_gallery_html(self, images: list[tuple[dict, str, str | None]]) -> str:
        """Render validated selections in reading order, centering an unpaired final image."""
        if not images:
            return ""
        cells = []
        for index, (selection, word, filename) in enumerate(images, start=1):
            span = "grid-column:1 / -1;" if index == len(images) and index % 2 else ""
            cells.append(
                f'<div style="{span}min-width:0;text-align:center;">'
                f"{self.media_html(selection, word, filename)}</div>"
            )
        return (
            '<div class="af-image-gallery" style="display:grid;'
            'grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;align-items:center;">'
            + "".join(cells)
            + "</div>"
        )

    def record_use(self, identifier: str, save_id: str):
        if self.candidate(identifier)["metadata"]["provider"] != "unsplash":
            return
        with self.db() as db:
            db.execute(
                "INSERT OR IGNORE INTO usage_events VALUES (?,?,'pending',0)", (save_id, identifier)
            )
        self._wake.set()

    def _track_loop(self):
        while not self._closed.is_set():
            self._wake.wait(60)
            self._wake.clear()
            if self._closed.is_set():
                break
            self.flush_usage()

    def flush_usage(self):
        with self.db() as db:
            rows = db.execute(
                "SELECT * FROM usage_events WHERE state='pending' AND retry_at<=?", (time.time(),)
            ).fetchall()
        for row in rows:
            if self._closed.is_set():
                break
            try:
                self.sources.track(self.candidate(row["candidate"])["metadata"]["downloadLocation"])
            except (ImageError, QuotaStop, OSError):
                with self.db() as db:
                    db.execute(
                        "UPDATE usage_events SET retry_at=? WHERE id=?",
                        (time.time() + 60, row["id"]),
                    )
                break
            else:
                with self.db() as db:
                    db.execute("UPDATE usage_events SET state='done' WHERE id=?", (row["id"],))
