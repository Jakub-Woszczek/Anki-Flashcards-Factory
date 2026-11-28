"""Compile a one-note-per-page visual comparison with the Typst CLI."""

import argparse
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from backend.settings import data_root, load_environment
from tools.image_benchmark import (
    BenchmarkError,
    ImageSearch,
    json_write,
    public_url,
    result_providers,
)
from tools.image_benchmark_quota import QuotaStop

NAMES = {
    "unsplash": "Unsplash",
    "pixabay": "Pixabay",
    "commons": "Wikimedia Commons",
    "openverse": "Openverse",
}


def asset_path(run: Path, relative: str) -> str:
    """Map saved local assets to the PDF source directory, confining reads to this run."""
    path = (run / relative).resolve()
    if not path.is_relative_to(run.resolve()) or not path.is_file():
        raise BenchmarkError("Missing or out-of-run PDF image asset")
    return os.path.relpath(path, (run / "pdf").resolve())


def track_download(client: ImageSearch, identifier: str, image: dict) -> None:
    key = os.getenv("UNSPLASH_ACCESS_KEY", "").strip()
    if not key:
        raise BenchmarkError("Missing UNSPLASH_ACCESS_KEY for export download tracking")
    tracking = parse_qs(urlsplit(image["preview_url"]).query).get("ixid", [])
    endpoint = f"https://api.unsplash.com/photos/{quote(identifier, safe='')}/download"
    if tracking:
        endpoint += "?" + urlencode({"ixid": tracking[0]})
    if image.get("download_location"):
        endpoint = image["download_location"]
        parsed = urlsplit(endpoint)
        if parsed.scheme != "https" or parsed.netloc != "api.unsplash.com":
            raise BenchmarkError("Unexpected Unsplash download-event host")
    client.request("GET", endpoint, headers={"Authorization": f"Client-ID {key}"})


def flush_download_events(run: Path, *, wait: bool = False) -> int:
    ledger_path = run / "pdf" / "unsplash" / "downloads.json"
    ledger = json.loads(ledger_path.read_text())
    results = json.loads((run / "results.json").read_text())
    photos = {
        image["id"]: image
        for row in results["searches"].values()
        if row["provider"] == "unsplash"
        for image in row["images"]
    }
    client = ImageSearch(run.parent, pause=2)
    deadline = time.monotonic() + 3 * 3600
    for identifier, saved in ledger.items():
        if saved.get("download_tracked") or not saved.get("path"):
            continue
        while True:
            try:
                track_download(client, identifier, photos[identifier])
                saved["download_tracked"] = True
                saved.pop("download_pending", None)
                json_write(ledger_path, ledger)
                print(f"Export event recorded for {identifier}", flush=True)
                break
            except QuotaStop:
                remaining = sum(
                    not photo.get("download_tracked", False) for photo in ledger.values()
                )
                if not wait or time.monotonic() >= deadline:
                    print(f"{remaining} export events remain queued; quota reserve preserved")
                    return 2
                print(f"Waiting for quota reset; {remaining} export events queued", flush=True)
                time.sleep(60)
    print("All export download events recorded", flush=True)
    return 0


def unsplash_assets(run: Path, results: dict, *, download: bool) -> dict[str, str]:
    folder = run / "pdf" / "unsplash"
    folder.mkdir(parents=True, exist_ok=True)
    ledger_path = folder / "downloads.json"
    ledger = json.loads(ledger_path.read_text()) if ledger_path.exists() else {}
    photos = {
        image["id"]: image
        for row in results["searches"].values()
        if row["provider"] == "unsplash"
        for image in row["images"][: results.get("images_per_search", 3)]
    }
    paths = {}
    client = None
    for index, (identifier, image) in enumerate(photos.items(), 1):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", identifier):
            raise BenchmarkError("Invalid Unsplash photo ID in saved results")
        saved = ledger.get(identifier, {})
        if saved.get("path") and (run / "pdf" / saved["path"]).is_file():
            paths[identifier] = asset_path(run, "pdf/" + saved["path"])
            continue
        if not download:
            raise BenchmarkError("Unsplash PDF previews missing; use --download-unsplash once")
        if client is None:
            client = ImageSearch(run.parent, pause=0.2)
        if not saved.get("download_tracked"):
            try:
                track_download(client, identifier, image)
                saved["download_tracked"] = True
                saved.pop("download_pending", None)
            except QuotaStop:
                # Download-event delivery is asynchronous; CDN image reads are unmetered.
                saved["download_pending"] = True
            ledger[identifier] = saved
            json_write(ledger_path, ledger)
        relative = client.download(
            image["preview_url"],
            folder / identifier,
            allowed_hosts={"images.unsplash.com"},
        )
        saved["path"] = "unsplash/" + Path(relative).name
        ledger[identifier] = saved
        json_write(ledger_path, ledger)
        paths[identifier] = asset_path(run, "pdf/" + saved["path"])
        print(f"PDF Unsplash image {index}/{len(photos)} ready", flush=True)
    return paths


def manifest(run: Path, sample: dict, results: dict, unsplash: dict[str, str]) -> dict:
    notes = []
    count = results.get("images_per_search", 3)
    providers = result_providers(results)
    for note in sample["notes"]:
        identifier = str(note["note_id"])
        prepared = results.get("queries", {}).get(identifier)
        rows = []
        for provider in providers:
            cells: list[dict[str, Any]] = []
            for strategy in ("direct", "meaning-aware"):
                search = results["searches"].get(f"{identifier}/{strategy}/{provider}")
                for rank in range(count):
                    images = search["images"] if search else []
                    if rank < len(images):
                        image = images[rank]
                        path = (
                            unsplash[image["id"]]
                            if provider == "unsplash"
                            else asset_path(run, image["local_preview"])
                        )
                        cells.append(
                            {
                                "path": path,
                                "creator": image["creator"],
                                "license": image["license"],
                                "url": public_url(image["page_url"]),
                                "creator_url": public_url(
                                    image.get("creator_url") or image["page_url"]
                                ),
                                "license_url": public_url(image["license_url"]),
                                "message": "",
                            }
                        )
                    else:
                        message = "No result"
                        if not search:
                            message = "Not searched"
                        elif search["status"] == "error":
                            message = search["error"]
                        cells.append({"path": "", "message": message})
            rows.append({"provider": NAMES[provider], "cells": cells})
        references = note.get("reference_images", [])
        notes.append(
            {
                "word": note["word"],
                "translation": note["translation"] or "(Polish field empty)",
                "note_id": identifier,
                "direct_query": note["word"],
                "prepared_query": prepared["query"] if prepared else "Not supplied",
                "prepared_label": "Llama query"
                if prepared and prepared.get("model_digest")
                else "Meaning-aware",
                "method": prepared["method"] if prepared else "Direct search only",
                "reference": asset_path(run, references[0]) if references else "",
                "rows": rows,
            }
        )
    return {
        "run_id": run.name,
        "notes": notes,
        "images_per_search": count,
        "provider_count": len(providers),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument(
        "--download-unsplash",
        action="store_true",
        help="Fetch export previews and record Unsplash download events",
    )
    parser.add_argument(
        "--flush-download-events",
        action="store_true",
        help="Deliver only queued export events; no searches or PDF rendering",
    )
    parser.add_argument(
        "--wait-for-quota",
        action="store_true",
        help="Wait up to three hours for quota while flushing queued events",
    )
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.run_id):
        parser.error("--run-id must be a simple directory name")
    compiler = shutil.which("typst")
    if not compiler:
        parser.error("Install the Typst CLI before exporting")
    load_environment()
    try:
        run = data_root() / "experiments" / "image-search" / args.run_id
        if args.flush_download_events:
            return flush_download_events(run, wait=args.wait_for_quota)
        sample = json.loads((run / "sample.json").read_text())
        results = json.loads((run / "results.json").read_text())
        (run / "pdf").mkdir(exist_ok=True)
        photos = unsplash_assets(run, results, download=args.download_unsplash)
        json_write(run / "pdf" / "manifest.json", manifest(run, sample, results, photos))
        source = run / "pdf" / "report.typ"
        shutil.copyfile(Path(__file__).with_suffix(".typ"), source)
        output = run / "report.pdf"
        subprocess.run(
            [compiler, "compile", "--root", str(run), str(source), str(output)],
            check=True,
            timeout=120,
        )
    except (BenchmarkError, QuotaStop, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"PDF export stopped: {error}")
        return 1
    print(f"PDF: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
