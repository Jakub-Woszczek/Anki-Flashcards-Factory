"""Experimental, explicitly live image search: python -m tools.image_benchmark --help."""

import argparse
import base64
import binascii
import hashlib
import html
import json
import os
import random
import re
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

import requests
from bs4 import BeautifulSoup

from backend.settings import data_root, load_environment
from tools.image_benchmark_quota import QuotaStop, RequestBudget

PROVIDERS = ("unsplash", "pixabay")
HISTORICAL_PROVIDERS = (*PROVIDERS, "commons", "openverse")
IMAGE_MODEL = "Basic [reverse+audio+image]"
USER_AGENT = "AnkiFlashcardsFactory-ImageBenchmark/0.1 (personal vocabulary research)"
READ_ACTIONS = {"version", "getActiveProfile", "findNotes", "notesInfo", "retrieveMediaFile"}
MAX_IMAGE_BYTES = 10 * 1024 * 1024
CACHE_SECONDS = 24 * 60 * 60
MEDIA_HOSTS = {
    "upload.wikimedia.org",
    "thumb.wikimedia.org",
    "api.openverse.org",
    "cdn.pixabay.com",
    "pixabay.com",
}


class BenchmarkError(Exception):
    """An error safe to print: never includes credentials, request URLs, or response bodies."""


def result_providers(results: dict) -> list[str]:
    if "providers" in results:
        return results["providers"]
    present = {row["provider"] for row in results["searches"].values()}
    return [provider for provider in HISTORICAL_PROVIDERS if provider in present] or list(PROVIDERS)


def plain(value: str) -> str:
    return BeautifulSoup(value, "html.parser").get_text(" ", strip=True)


def json_write(path: Path, value: Any) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def public_url(value: str) -> str:
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        return ""
    return value


def image_extension(data: bytes) -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return ".webp"
    raise BenchmarkError("Unsupported image signature (expected JPEG, PNG, GIF, or WebP)")


def image_result(
    *,
    identifier: Any,
    title: str,
    preview: str,
    page: str,
    creator: str,
    license_name: str,
    license_url: str,
    source: str,
    creator_url: str = "",
) -> dict[str, Any]:
    return {
        "id": str(identifier),
        "title": plain(title),
        "preview_url": public_url(preview),
        "page_url": public_url(page),
        "creator": plain(creator),
        "license": license_name,
        "license_url": public_url(license_url),
        "source": source,
        "creator_url": public_url(creator_url),
    }


class ImageSearch:
    def __init__(self, root: Path, *, pause: float = 2.0):
        self.root = root
        self.cache = root / "cache"
        self.cache.mkdir(parents=True, exist_ok=True)
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.pause = pause
        self.last_request: dict[str, float] = {}
        self.token = ""
        self.budget = RequestBudget(root)

    def request(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        host = urlsplit(url).netloc
        provider = {"api.unsplash.com": "unsplash", "pixabay.com": "pixabay"}.get(host)
        if provider:
            kind = "export" if urlsplit(url).path.endswith("/download") else "search"
            self.budget.check(provider, 1, kind=kind, reserve=True)
        delay = self.pause - (time.monotonic() - self.last_request.get(host, 0))
        if delay > 0:
            time.sleep(delay)
        self.last_request[host] = time.monotonic()
        try:
            response = self.session.request(
                method, url, timeout=(10, 30), allow_redirects=False, **kwargs
            )
        except requests.RequestException as error:
            # requests exceptions can contain the Pixabay key in the query string.
            raise BenchmarkError(f"Network failure ({type(error).__name__})") from None
        if provider:
            self.budget.observe(provider, response.headers, response.status_code)
        if response.status_code != 200:
            status = response.status_code
            kind = "authentication rejected" if status == 401 else "request failed"
            if status == 403:
                kind = "forbidden (credentials, permissions, or provider filtering)"
            if status == 429:
                kind = "rate limited; retry later"
            raise BenchmarkError(f"HTTP {status}: {kind}")
        try:
            value = response.json()
        except ValueError:
            raise BenchmarkError("Response was not JSON") from None
        if not isinstance(value, dict):
            raise BenchmarkError("Response was not a JSON object")
        return value

    def openverse_headers(self) -> dict[str, str]:
        identifier = os.getenv("OPENVERSE_CLIENT_ID", "").strip()
        secret = os.getenv("OPENVERSE_CLIENT_SECRET", "").strip()
        if not identifier and not secret:
            return {}
        if not identifier or not secret:
            raise BenchmarkError("Openverse needs both client ID and secret, or neither")
        if not self.token:
            value = self.request(
                "POST",
                "https://api.openverse.org/v1/auth_tokens/token/",
                data={
                    "grant_type": "client_credentials",
                    "client_id": identifier,
                    "client_secret": secret,
                },
            )
            self.token = value.get("access_token", "")
            if not self.token:
                raise BenchmarkError("Openverse did not issue an access token")
        return {"Authorization": f"Bearer {self.token}"}

    def search(self, provider: str, query: str, count: int, *, fresh: bool = False) -> dict:
        key = hashlib.sha256(json.dumps([provider, query, count, 1]).encode()).hexdigest()
        cache_file = self.cache / f"{key}.json"
        if not fresh and cache_file.exists():
            saved = json.loads(cache_file.read_text())
            if 0 <= time.time() - saved["timestamp"] < CACHE_SECONDS:
                return {**saved, "cached": True}
        start = time.monotonic()
        result: dict[str, Any] = {
            "provider": provider,
            "query": query,
            "images": [],
            "cached": False,
            "timestamp": time.time(),
        }
        try:
            result["images"] = self.fetch(provider, query, count)
            result["status"] = "ok" if result["images"] else "empty"
        except BenchmarkError as error:
            result.update(status="error", error=str(error))
        except (KeyError, TypeError, ValueError, AttributeError):
            result.update(status="error", error="Unexpected provider response schema")
        result["elapsed_seconds"] = round(time.monotonic() - start, 3)
        if result["status"] != "error":
            json_write(cache_file, result)
        return result

    def fetch(self, provider: str, query: str, count: int) -> list[dict[str, Any]]:
        if provider == "unsplash":
            key = os.getenv("UNSPLASH_ACCESS_KEY", "").strip()
            if not key:
                raise BenchmarkError("Missing UNSPLASH_ACCESS_KEY")
            value = self.request(
                "GET",
                "https://api.unsplash.com/search/photos",
                headers={"Authorization": f"Client-ID {key}", "Accept-Version": "v1"},
                params={"query": query, "per_page": count, "content_filter": "high"},
            )
            return [
                {
                    **image_result(
                        identifier=item["id"],
                        title=item.get("alt_description") or "",
                        preview=item["urls"]["small"],
                        page=item["links"]["html"]
                        + "?utm_source=anki_flashcards_factory&utm_medium=referral",
                        creator=item["user"]["name"],
                        creator_url=item["user"]["links"]["html"]
                        + "?utm_source=anki_flashcards_factory&utm_medium=referral",
                        license_name="Unsplash License",
                        license_url="https://unsplash.com/license",
                        source="unsplash",
                    ),
                    "download_location": public_url(item["links"]["download_location"]),
                }
                for item in value["results"][:count]
            ]
        if provider == "pixabay":
            key = os.getenv("PIXABAY_API_KEY", "").strip()
            if not key:
                raise BenchmarkError("Missing PIXABAY_API_KEY")
            value = self.request(
                "GET",
                "https://pixabay.com/api/",
                params={
                    "key": key,
                    "q": query,
                    "lang": "en",
                    "per_page": max(3, count),
                    "safesearch": "true",
                    "image_type": "all",
                    "order": "popular",
                },
            )
            return [
                image_result(
                    identifier=item["id"],
                    title=item.get("tags", ""),
                    preview=item["webformatURL"],
                    page=item["pageURL"],
                    creator=item["user"],
                    license_name="Pixabay Content License",
                    license_url="https://pixabay.com/service/license-summary/",
                    source="pixabay",
                )
                for item in value["hits"][:count]
            ]
        if provider == "commons":
            value = self.request(
                "GET",
                "https://commons.wikimedia.org/w/api.php",
                params={
                    "action": "query",
                    "format": "json",
                    "formatversion": 2,
                    "generator": "search",
                    "gsrsearch": query + " filetype:bitmap",
                    "gsrnamespace": 6,
                    "gsrlimit": count,
                    "prop": "imageinfo",
                    "iiprop": "url|extmetadata",
                    "iiurlwidth": 400,
                },
            )
            if "error" in value:
                raise BenchmarkError("Commons returned an API error")
            images = []
            for item in sorted(
                value.get("query", {}).get("pages", []), key=lambda page: page.get("index", 0)
            ):
                info = item.get("imageinfo", [{}])[0]
                metadata = info.get("extmetadata", {})
                images.append(
                    image_result(
                        identifier=item["pageid"],
                        title=item["title"],
                        preview=info.get("thumburl", ""),
                        page=info.get("descriptionurl", ""),
                        creator=metadata.get("Artist", {}).get("value", "Unknown"),
                        license_name=metadata.get("LicenseShortName", {}).get("value", "Unknown"),
                        license_url=metadata.get("LicenseUrl", {}).get("value", ""),
                        source="wikimedia",
                    )
                )
            return images
        if provider == "openverse":
            value = self.request(
                "GET",
                "https://api.openverse.org/v1/images/",
                headers=self.openverse_headers(),
                params={"q": query, "page_size": count},
            )
            return [
                image_result(
                    identifier=item["id"],
                    title=item.get("title") or "",
                    preview=item.get("thumbnail") or "",
                    page=item["foreign_landing_url"],
                    creator=item.get("creator") or "Unknown",
                    license_name=f"{item['license']} {item.get('license_version', '')}".strip(),
                    license_url=item.get("license_url") or "",
                    source=item["source"],
                )
                for item in value["results"][:count]
            ]
        raise BenchmarkError("Unknown provider")

    def download(
        self, url: str, destination: Path, *, allowed_hosts: set[str] | None = None
    ) -> str:
        parsed = urlsplit(url)
        if not public_url(url) or parsed.hostname not in (
            MEDIA_HOSTS if allowed_hosts is None else allowed_hosts
        ):
            raise BenchmarkError("Preview download host not allowlisted")
        try:
            # No API credentials or cross-host redirects on image downloads.
            with self.session.get(
                url, stream=True, timeout=(10, 30), allow_redirects=False
            ) as response:
                if response.status_code != 200:
                    raise BenchmarkError(f"Preview HTTP {response.status_code}")
                if not response.headers.get("Content-Type", "").lower().startswith("image/"):
                    raise BenchmarkError("Preview response was not an image")
                data = bytearray()
                for chunk in response.iter_content(65536):
                    data.extend(chunk)
                    if len(data) > MAX_IMAGE_BYTES:
                        raise BenchmarkError("Preview exceeded 10 MiB")
        except requests.RequestException as error:
            raise BenchmarkError(f"Preview network failure ({type(error).__name__})") from None
        path = destination.with_suffix(image_extension(bytes(data)))
        path.write_bytes(data)
        return f"assets/{path.name}"


def anki_read(action: str, **params: Any) -> Any:
    if action not in READ_ACTIONS:
        raise BenchmarkError("Anki action is not in the read-only allowlist")
    try:
        response = requests.post(
            os.getenv("ANKI_URL", "http://127.0.0.1:8765"),
            json={"action": action, "version": 6, "params": params},
            timeout=(5, 20),
        )
        response.raise_for_status()
        value = response.json()
    except (requests.RequestException, ValueError) as error:
        raise BenchmarkError(f"Anki {action} unavailable ({type(error).__name__})") from None
    if value.get("error") is not None:
        raise BenchmarkError(f"Anki rejected read action {action}")
    return value["result"]


def sample_notes(root: Path, count: int, seed: int) -> Path:
    previous_ids, previous_words, previous_runs = set(), set(), []
    for path in sorted(root.glob("*/sample.json")):
        previous = json.loads(path.read_text())
        previous_runs.append(path.parent.name)
        for note in previous["notes"]:
            previous_ids.add(note["note_id"])
            previous_words.add(" ".join(note["word"].casefold().split()))
    profile = anki_read("getActiveProfile")
    ids = anki_read("findNotes", query="note:" + json.dumps(IMAGE_MODEL))
    if not isinstance(ids, list) or len(ids) < count:
        raise BenchmarkError(f"Need {count} image-type notes; found {len(ids or [])}")
    notes = anki_read("notesInfo", notes=ids)
    if len(notes) != len(ids) or {note["noteId"] for note in notes} != set(ids):
        raise BenchmarkError("Incomplete Anki sample response")
    by_id = {note["noteId"]: note for note in notes}
    candidates = {}
    for identifier in sorted(ids):
        word = plain(by_id[identifier]["fields"]["en_word"]["value"])
        normalized = " ".join(word.casefold().split())
        if identifier not in previous_ids and normalized and normalized not in previous_words:
            candidates.setdefault(normalized, identifier)
    if len(candidates) < count:
        raise BenchmarkError(f"Only {len(candidates)} unseen image-note words remain")
    selected = random.Random(seed).sample(sorted(candidates.values()), count)
    sample = []
    for identifier in selected:
        note = by_id[identifier]
        if note["modelName"] != IMAGE_MODEL:
            raise BenchmarkError("Sample note changed type")
        fields = note["fields"]
        word, translation = (
            plain(fields["en_word"]["value"]),
            plain(fields["pl_translation"]["value"]),
        )
        if not word:
            raise BenchmarkError("Sample contains an empty English field")
        sample.append(
            {
                "note_id": identifier,
                "word": word,
                "translation": translation,
                "model": note["modelName"],
                "image_html": fields["image"]["value"],
            }
        )
    if anki_read("getActiveProfile") != profile:
        raise BenchmarkError("Anki profile changed during sample read")
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run = root / run_id
    run.mkdir()
    (run / "assets").mkdir()
    for note in sample:
        references = BeautifulSoup(note.pop("image_html"), "html.parser").find_all("img")
        note["reference_images"] = []
        for index, image in enumerate(references[:3]):
            name = unquote(str(image.get("src", "")))
            if "/" in name or "\\" in name or not name:
                note.setdefault("reference_errors", []).append("Non-local reference image skipped")
                continue
            try:
                encoded = anki_read("retrieveMediaFile", filename=name)
                if not encoded or len(encoded) > MAX_IMAGE_BYTES * 4 // 3 + 4:
                    raise BenchmarkError("Reference media missing or larger than 10 MiB")
                data = base64.b64decode(encoded, validate=True)
                extension = image_extension(data)
                asset = f"reference-{note['note_id']}-{index}{extension}"
                (run / "assets" / asset).write_bytes(data)
                note["reference_images"].append(f"assets/{asset}")
            except (BenchmarkError, binascii.Error) as error:
                note.setdefault("reference_errors", []).append(str(error))
    if anki_read("getActiveProfile") != profile:
        raise BenchmarkError("Anki profile changed during media read; sample not finalized")
    json_write(
        run / "sample.json",
        {
            "profile": profile,
            "model": IMAGE_MODEL,
            "population": len(ids),
            "seed": seed,
            "unseen_candidates": len(candidates),
            "excluded_runs": previous_runs,
            "notes": sample,
        },
    )
    print(f"Sample: {run}")
    for note in sample:
        print(f"  {note['note_id']}: {note['word']} — {note['translation']}")
    return run


def link(url: str, label: str) -> str:
    safe = public_url(url)
    if not safe:
        return html.escape(label)
    return f'<a href="{html.escape(safe, quote=True)}">{html.escape(label)}</a>'


def preview(url: str) -> str:
    safe = url if url.startswith("assets/") and ".." not in url else public_url(url)
    return (
        f'<img src="{html.escape(safe, quote=True)}" width="240" alt="Image preview">'
        if safe
        else "Preview unavailable"
    )


def report(run: Path, sample: dict, results: dict) -> None:
    rows = list(results["searches"].values())
    providers = result_providers(results)
    count = results.get("images_per_search", 3)
    lines = [
        "# Anki image-search benchmark",
        "",
        f"Run: `{run.name}`. Sample: {len(sample['notes'])} notes of "
        f"`{sample['model']}`; population {sample['population']}; seed {sample['seed']}.",
        "",
        "All Anki access was read-only. Existing images are reference material, not search input.",
        "Pexels excluded at the owner's request: new API key issuance paused.",
        "",
        "Direct = stored English, with HTML removed. Meaning-aware = explicitly saved query "
        "from English + Polish; preparation method is recorded below. Provider order is retained.",
        "Providers: " + ", ".join(providers) + ". Pixabay includes photos and illustrations. "
        "Historic Commons results use bitmap files; newer runs exclude Commons and Openverse.",
        "",
        "Unsplash previews are hotlinked and require internet; other previews are local when "
        "download succeeds. Broken previews keep a source link and an explicit error.",
        "",
        "## Execution summary",
        "",
        "Latency is search/token-request wall time (including pacing), not quality. Cached "
        "searches are counted separately. No automatic relevance scores are claimed.",
        "",
        "| Provider | OK | Empty | Failed | Images | Cache hits | Local previews | Preview errors |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for provider in providers:
        subset = [row for row in rows if row["provider"] == provider]
        counts = Counter(row["status"] for row in subset)
        images = [image for row in subset for image in row["images"]]
        lines.append(
            f"| {provider} | {counts['ok']} | {counts['empty']} | {counts['error']} | "
            f"{sum(len(row['images']) for row in subset)} | "
            f"{sum(row['cached'] for row in subset)} | "
            f"{sum(bool(image.get('local_preview')) for image in images)} | "
            f"{sum(bool(image.get('preview_error')) for image in images)} |"
        )
    lines += [
        "",
        "## Human evaluation",
        "",
        "For each note/strategy/provider, fill in: top-1 correct meaning (0/1), any useful "
        f"image among the returned top {count} (0/1), preferred rank, and comments. Leave unreviewed "
        "rows blank. Access failures are not relevance misses. A 10-note sample is exploratory.",
        "",
        "Detailed source metadata and timings are retained in `results.json`.",
        "Local-model runs also retain the exact prompt, model digest, raw responses, and "
        "generation options in `llama-generation.json`; queries are not manually corrected.",
        "",
    ]
    for note in sample["notes"]:
        identifier = str(note["note_id"])
        lines += [
            f"## {html.escape(note['word'])}",
            "",
            f"**Polish:** {html.escape(note['translation'])}<br>",
            f"**Note ID:** `{identifier}` · **Type:** `{note['model']}`",
            "",
            "**Existing image:**",
            "",
        ]
        lines.extend(preview(path) for path in note["reference_images"])
        lines.extend(html.escape(error) for error in note.get("reference_errors", []))
        if not note["reference_images"]:
            lines.append("No local reference preview available.")
        for strategy in ("direct", "meaning-aware"):
            if strategy == "meaning-aware" and identifier not in results.get("queries", {}):
                continue
            lines += ["", f"### {strategy}", ""]
            if strategy == "meaning-aware":
                prepared = results["queries"][identifier]
                lines += [f"Preparation: {html.escape(prepared['method'])}", ""]
            for provider in providers:
                key = f"{identifier}/{strategy}/{provider}"
                row = results["searches"].get(key)
                lines += [f"#### {provider}", ""]
                if row is None:
                    lines += ["Pending.", ""]
                    continue
                lines += [
                    f"Query: **{html.escape(row['query'])}** · Status: `{row['status']}` · "
                    f"{row['elapsed_seconds']} s · Cached: {row['cached']}",
                    "",
                ]
                if row["status"] == "error":
                    lines += [html.escape(row["error"]), ""]
                elif not row["images"]:
                    lines += ["No results returned.", ""]
                for rank, image in enumerate(row["images"], 1):
                    image_url = image.get("local_preview") or image["preview_url"]
                    lines += [
                        f"**{rank}. {html.escape(image['title'])}**<br>",
                        preview(image_url),
                        "<br>"
                        + link(image["page_url"], "Source")
                        + " · "
                        + link(image.get("creator_url") or image["page_url"], image["creator"])
                        + " · "
                        + link(image["license_url"], image["license"])
                        + " · "
                        + html.escape(image["source"]),
                        "",
                    ]
                    if image.get("overlap"):
                        lines += ["Overlap: " + html.escape(image["overlap"]), ""]
                    if image.get("preview_error"):
                        lines += ["Preview: " + html.escape(image["preview_error"]), ""]
                if row.get("previous_attempts"):
                    lines += [
                        f"Earlier attempts: {len(row['previous_attempts'])}; "
                        "preserved in results.json.",
                        "",
                    ]
            lines += [
                f"| Provider | Top-1 correct (0/1) | Useful in top {count} (0/1) | Best rank | Notes |",
                "| --- | --- | --- | --- | --- |",
            ]
            lines.extend(f"| {provider} | | | | |" for provider in providers)
    (run / "report.md").write_text("\n".join(lines) + "\n")


def save_previews(run: Path, row: dict, client: ImageSearch, key: str) -> None:
    for rank, image in enumerate(row["images"], 1):
        if row["provider"] == "openverse" and image["source"] == "wikimedia":
            image["overlap"] = "Wikimedia source; may overlap with Commons results"
        if row["provider"] == "unsplash" or not image["preview_url"]:
            continue
        if image.get("local_preview") and (run / image["local_preview"]).is_file():
            continue
        try:
            image["local_preview"] = client.download(
                image["preview_url"],
                run / "assets" / f"{key.replace('/', '-')}-{rank}",
            )
            image.pop("preview_error", None)
        except BenchmarkError as error:
            image["preview_error"] = str(error)


def run_searches(
    run: Path,
    client: ImageSearch,
    count: int,
    *,
    retry_errors: bool = False,
    retry_previews: bool = False,
) -> None:
    sample = json.loads((run / "sample.json").read_text())
    query_file = run / "queries.json"
    queries = json.loads(query_file.read_text()) if query_file.exists() else {}
    note_ids = {str(note["note_id"]) for note in sample["notes"]}
    if set(queries) - note_ids:
        raise BenchmarkError("Query file contains notes outside the saved sample")
    for query in queries.values():
        if (
            not isinstance(query, dict)
            or not isinstance(query.get("query"), str)
            or not 1 <= len(query["query"].strip()) <= 100
            or not query.get("method")
        ):
            raise BenchmarkError("Each prepared query needs query (1–100 chars) and method")
    result_file = run / "results.json"
    results = (
        json.loads(result_file.read_text())
        if result_file.exists()
        else {
            "searches": {},
            "queries": queries,
            "images_per_search": count,
            "providers": list(PROVIDERS),
        }
    )
    if results["queries"] != queries or results["images_per_search"] != count:
        raise BenchmarkError("Queries/count changed; use a separate run for a different experiment")
    if result_providers(results) != list(PROVIDERS):
        raise BenchmarkError("Historical provider set: regenerate its report or use a new sample")
    results["providers"] = list(PROVIDERS)
    if isinstance(client, ImageSearch):
        for provider in PROVIDERS:
            pending = sum(
                1
                for note in sample["notes"]
                for strategy in ("direct", "meaning-aware")
                if (strategy == "direct" or str(note["note_id"]) in queries)
                and (
                    f"{note['note_id']}/{strategy}/{provider}" not in results["searches"]
                    or (
                        retry_errors
                        and results["searches"][f"{note['note_id']}/{strategy}/{provider}"][
                            "status"
                        ]
                        == "error"
                    )
                )
            )
            if pending:
                client.budget.check(provider, pending)
    report(run, sample, results)
    for note in sample["notes"]:
        identifier = str(note["note_id"])
        strategies = {"direct": note["word"]}
        if identifier in queries:
            strategies["meaning-aware"] = queries[identifier]["query"].strip()
        for strategy, query in strategies.items():
            for provider in PROVIDERS:
                key = f"{identifier}/{strategy}/{provider}"
                previous = results["searches"].get(key)
                if previous is not None and not (retry_errors and previous["status"] == "error"):
                    if retry_previews:
                        save_previews(run, previous, client, key)
                        json_write(result_file, results)
                        report(run, sample, results)
                    continue
                row = client.search(provider, query, count)
                if previous is not None:
                    history = previous.pop("previous_attempts", [])
                    row["previous_attempts"] = [*history, previous]
                save_previews(run, row, client, key)
                results["searches"][key] = row
                if isinstance(client, ImageSearch):
                    results["request_budget"] = client.budget.snapshot()
                json_write(result_file, results)
                report(run, sample, results)
                print(
                    f"{note['word']} / {strategy} / {provider}: {row['status']} "
                    f"({len(row['images'])} images)"
                    + (f" — {row['error']}" if row["status"] == "error" else ""),
                    flush=True,
                )
    print(f"Report: {run / 'report.md'}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("preflight", "sample", "run", "report"))
    parser.add_argument("--notes", type=int, default=10)
    parser.add_argument("--images", type=int, default=5)
    parser.add_argument("--seed", type=int, default=20261128)
    parser.add_argument("--run-id", help="Existing run directory name under the data root")
    parser.add_argument(
        "--retry-errors",
        action="store_true",
        help="Retry saved failed searches once; preserve attempt history",
    )
    parser.add_argument(
        "--retry-previews",
        action="store_true",
        help="Download missing previews from saved results, without repeating searches",
    )
    args = parser.parse_args(argv)
    if not 1 <= args.notes <= 50 or not 1 <= args.images <= 10:
        parser.error("--notes must be 1–50; --images must be 1–10")
    if args.run_id and not re.fullmatch(r"[A-Za-z0-9_-]+", args.run_id):
        parser.error("--run-id must be a simple directory name")
    load_environment()
    try:
        root = data_root() / "experiments" / "image-search"
        root.mkdir(parents=True, exist_ok=True)
        if args.action == "preflight":
            client = ImageSearch(root)
            statuses: dict[str, Any] = {}
            try:
                anki_read("getActiveProfile")
                statuses["anki"] = "reachable"
            except BenchmarkError as error:
                statuses["anki"] = str(error)
            for provider in PROVIDERS:
                result = client.search(provider, "apple", 3, fresh=True)
                statuses[provider] = {
                    "status": result["status"],
                    "error": result.get("error"),
                    "images": len(result["images"]),
                }
            json_write(root / "preflight.json", statuses)
            print(json.dumps(statuses, indent=2))
        elif args.action == "sample":
            sample_notes(root, args.notes, args.seed)
        else:
            if not args.run_id:
                parser.error("--run-id is required for run/report")
            run = root / args.run_id
            if args.action == "run":
                run_searches(
                    run,
                    ImageSearch(root),
                    args.images,
                    retry_errors=args.retry_errors,
                    retry_previews=args.retry_previews,
                )
            else:
                report(
                    run,
                    json.loads((run / "sample.json").read_text()),
                    json.loads((run / "results.json").read_text()),
                )
    except (BenchmarkError, QuotaStop, OSError, ValueError) as error:
        print(f"Benchmark stopped: {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
