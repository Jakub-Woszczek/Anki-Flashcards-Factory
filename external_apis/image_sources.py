"""Bounded image-provider requests; keys remain server-side and errors omit request URLs."""

import hashlib
import json
import os
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import requests

from backend.settings import image_quota_directory
from external_apis.diki_resources import file_lock
from external_apis.image_quota import RequestBudget

PROVIDERS = ("unsplash", "pixabay")
MAX_DOWNLOAD_BYTES = 10 * 1024 * 1024


class ImageError(Exception):
    pass


def image_url(value: str, provider: str) -> str:
    hosts = {
        "unsplash": {"images.unsplash.com"},
        "pixabay": {"pixabay.com", "cdn.pixabay.com"},
    }
    parts = urlsplit(value)
    if (
        parts.scheme != "https"
        or parts.netloc not in hosts.get(provider, set())
        or parts.username
        or parts.password
    ):
        raise ImageError("Unexpected image download host")
    return value


def bounded_unsplash_url(preview: str) -> str:
    parts = urlsplit(image_url(preview, "unsplash"))
    parameters = dict(parse_qsl(parts.query))
    parameters.update(w="800", h="800", fit="max", q="82", fm="jpg")
    return urlunsplit(parts._replace(query=urlencode(parameters)))


class ImageSources:
    def __init__(self, root: Path, *, quota_root: Path | None = None, session=None):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        quota_root = image_quota_directory() if quota_root is None else quota_root
        quota_root.mkdir(parents=True, exist_ok=True)
        self.budget = RequestBudget(quota_root)
        self.session = session or requests.Session()
        if session is None:
            self.session.trust_env = False

    def _json(self, provider: str, url: str, *, params=None, headers=None, kind="search"):
        self.budget.check(provider, 1, kind=kind, reserve=True)
        try:
            response = self.session.get(
                url, params=params, headers=headers, timeout=(5, 30), allow_redirects=False
            )
            self.budget.observe(provider, response.headers, response.status_code)
            if response.status_code != 200:
                raise ImageError(f"{provider}: HTTP {response.status_code}")
            value = response.json()
        except (requests.RequestException, ValueError) as error:
            raise ImageError(f"{provider}: request failed ({type(error).__name__})") from None
        if not isinstance(value, dict):
            raise ImageError(f"{provider}: invalid JSON response")
        return value

    def search(self, provider: str, query: str) -> dict:
        if provider not in PROVIDERS or not 1 <= len(query) <= 100:
            raise ImageError("Invalid image source or query")
        key = hashlib.sha256(json.dumps([provider, query, 5, 1]).encode()).hexdigest()
        path = self.root / f"{key}.json"
        with file_lock(self.root / f"{key}.lock"):
            if path.exists():
                try:
                    value = json.loads(path.read_text())
                    if 0 <= time.time() - value["time"] < 86400:
                        return {**value, "cached": True}
                except (OSError, ValueError, KeyError, TypeError):
                    pass
            # A fresh benchmark search with the same parameters is reusable source data.
            legacy = self.budget.path.parent / "cache" / f"{key}.json"
            if legacy.exists():
                try:
                    saved = json.loads(legacy.read_text())
                    if (
                        saved["status"] in {"ok", "empty"}
                        and 0 <= time.time() - saved["timestamp"] < 86400
                    ):
                        images = []
                        for item in saved["images"][:5]:
                            preview = image_url(item["preview_url"], provider)
                            images.append(
                                {
                                    "provider": provider,
                                    "providerId": item["id"],
                                    "title": item["title"],
                                    "previewUrl": preview,
                                    "downloadUrl": bounded_unsplash_url(preview)
                                    if provider == "unsplash"
                                    else preview,
                                    "sourceUrl": item["page_url"],
                                    "creator": item["creator"],
                                    "creatorUrl": item.get("creator_url") or item["page_url"],
                                    "downloadLocation": item.get("download_location", ""),
                                }
                            )
                        return {
                            "images": images,
                            "time": saved["timestamp"],
                            "cached": True,
                            "query": query,
                        }
                except (OSError, ValueError, KeyError, TypeError, ImageError):
                    pass
            key_value = os.getenv(
                "UNSPLASH_ACCESS_KEY" if provider == "unsplash" else "PIXABAY_API_KEY", ""
            ).strip()
            if not key_value:
                raise ImageError(f"Configure the {provider} API key in .env")
            if provider == "unsplash":
                value = self._json(
                    provider,
                    "https://api.unsplash.com/search/photos",
                    params={"query": query, "per_page": 5, "content_filter": "high"},
                    headers={"Authorization": f"Client-ID {key_value}", "Accept-Version": "v1"},
                )
                images = []
                for item in value["results"][:5]:
                    preview = image_url(item["urls"]["small"], provider)
                    download = bounded_unsplash_url(preview)
                    images.append(
                        {
                            "provider": provider,
                            "providerId": item["id"],
                            "title": item.get("alt_description") or "Unsplash image",
                            "previewUrl": preview,
                            "downloadUrl": download,
                            "sourceUrl": item["links"]["html"]
                            + "?utm_source=anki_flashcards_factory&utm_medium=referral",
                            "creator": item["user"]["name"],
                            "creatorUrl": item["user"]["links"]["html"]
                            + "?utm_source=anki_flashcards_factory&utm_medium=referral",
                            "downloadLocation": item["links"]["download_location"],
                        }
                    )
            else:
                value = self._json(
                    provider,
                    "https://pixabay.com/api/",
                    params={
                        "key": key_value,
                        "q": query,
                        "per_page": 5,
                        "lang": "en",
                        "safesearch": "true",
                        "image_type": "all",
                        "order": "popular",
                    },
                )
                images = [
                    {
                        "provider": provider,
                        "providerId": str(item["id"]),
                        "title": item.get("tags", "Pixabay image"),
                        "previewUrl": image_url(item["webformatURL"], provider),
                        "downloadUrl": image_url(item["webformatURL"], provider),
                        "sourceUrl": item["pageURL"],
                        "creator": item["user"],
                        "creatorUrl": item["pageURL"],
                    }
                    for item in value["hits"][:5]
                ]
            result = {"images": images, "time": time.time(), "cached": False, "query": query}
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps(result, ensure_ascii=False))
            temporary.replace(path)
            return result

    def download(self, provider: str, url: str) -> bytes:
        image_url(url, provider)
        try:
            with self.session.get(
                url, stream=True, timeout=(5, 30), allow_redirects=False
            ) as response:
                if response.status_code != 200:
                    raise ImageError(f"Image download returned HTTP {response.status_code}")
                if not response.headers.get("Content-Type", "").lower().startswith("image/"):
                    raise ImageError("Image response has the wrong content type")
                data = bytearray()
                for chunk in response.iter_content(65536):
                    data.extend(chunk)
                    if len(data) > MAX_DOWNLOAD_BYTES:
                        raise ImageError("Image exceeds the 10 MiB download limit")
                return bytes(data)
        except requests.RequestException as error:
            raise ImageError(f"Image download failed ({type(error).__name__})") from None

    def track(self, location: str):
        parts = urlsplit(location)
        if (
            parts.scheme != "https"
            or parts.netloc != "api.unsplash.com"
            or not parts.path.endswith("/download")
        ):
            raise ImageError("Invalid Unsplash download-event URL")
        key = os.getenv("UNSPLASH_ACCESS_KEY", "").strip()
        if not key:
            raise ImageError("Configure the Unsplash API key")
        self._json(
            "unsplash", location, headers={"Authorization": f"Client-ID {key}"}, kind="export"
        )

    def close(self):
        self.session.close()
