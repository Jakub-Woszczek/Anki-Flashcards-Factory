"""Discover only directly advertised vocabulary images in already-selected Diki entries."""

import hashlib
import io
import re
import warnings
from html import unescape
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import BeautifulSoup, Tag
from PIL import Image, UnidentifiedImageError

from external_apis.diki_entries import select_entries

IMAGE_PREFIX = "@diki-image:"
IMAGE_DISCOVERY_VERSION = 1


def vocabulary_image_url(value: str) -> str | None:
    try:
        url = urljoin("https://www.diki.pl/", value)
        parts = urlsplit(url)
        path = unquote(parts.path)
    except ValueError:
        return None
    if (
        parts.scheme != "https"
        or parts.netloc != "www.diki.pl"
        or parts.query
        or parts.fragment
        or "\\" in path
        or any(ord(char) < 32 for char in url + path)
        or not re.fullmatch(r"/images-common/words/[^/]+\.jpe?g", path, re.IGNORECASE)
        or ".." in path.rsplit("/", 1)[-1]
    ):
        return None
    return url


def entry_images(entries: list[Tag]) -> list[str]:
    urls = []
    for entry in entries:
        for image in entry.select(":scope > a.dictpict > img.pict"):
            source = image.get("src")
            if isinstance(source, str) and (url := vocabulary_image_url(source)):
                urls.append(url)
    return list(dict.fromkeys(urls))


def image_key(url: str) -> str:
    return IMAGE_PREFIX + hashlib.sha256(url.encode()).hexdigest()


def image_plans(content: bytes, query: str) -> list[dict]:
    document = content.decode()
    # Avoid building a DOM for pages that cannot contain the picture selector.
    if "dictpict" not in document and "dictpict" not in unescape(document):
        return []
    selection = select_entries(BeautifulSoup(document, "html.parser"), query, allow_unique=True)
    html_digest = hashlib.sha256(content).hexdigest()
    return [
        {
            "query": query,
            "url": url,
            "htmlDigest": html_digest,
            "discoveryVersion": IMAGE_DISCOVERY_VERSION,
        }
        for url in entry_images(selection.entries)
    ]


def validate_image_plan(plan):
    try:
        if (
            set(plan) != {"query", "url", "htmlDigest", "discoveryVersion"}
            or not isinstance(plan["query"], str)
            or not 1 <= len(plan["query"]) <= 500
            or " ".join(plan["query"].split()) != plan["query"]
            or "\0" in plan["query"]
            or not isinstance(plan["url"], str)
            or len(plan["url"]) > 2048
            or vocabulary_image_url(plan["url"]) != plan["url"]
            or not re.fullmatch(r"[a-f0-9]{64}", plan["htmlDigest"])
            or type(plan["discoveryVersion"]) is not int
            or plan["discoveryVersion"] != IMAGE_DISCOVERY_VERSION
        ):
            raise ValueError("Invalid Diki image plan")
        return plan
    except (TypeError, KeyError, AttributeError):
        raise ValueError("Malformed Diki image plan") from None


def validate_image_source(content: bytes, plan):
    validate_image_plan(plan)
    if hashlib.sha256(content).hexdigest() != plan["htmlDigest"] or plan not in image_plans(
        content, plan["query"]
    ):
        raise ValueError("Image plan does not match the retained selected-entry HTML")


def validate_diki_image(content: bytes):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as picture:
                if picture.format not in {"JPEG", "PNG"}:
                    raise ValueError(
                        f"Unsupported Diki image format: {picture.format} (expected JPEG or PNG)"
                    )
                if picture.width * picture.height > 24_000_000:
                    raise ValueError(
                        f"Diki image exceeds 24 megapixels: {picture.width} × {picture.height}"
                    )
                picture.load()
    except UnidentifiedImageError:
        raise ValueError("Diki image is not a recognized JPEG or PNG") from None
    except (OSError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ValueError("Diki image is corrupt or cannot be decoded") from None
