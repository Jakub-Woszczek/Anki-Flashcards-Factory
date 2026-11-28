"""Discover only directly advertised vocabulary images in already-selected Diki entries."""

import re
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import Tag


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
