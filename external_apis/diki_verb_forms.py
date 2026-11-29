"""Pure, meaning-scoped verb forms and advertised recording plans."""

import hashlib
import html
import json
import re
from typing import Any

from bs4 import BeautifulSoup, Tag

from external_apis.diki_audio import DISCOVERY_VERSION, _recording_url
from external_apis.diki_entries import select_entries

VERSION = 1
AUDIO_PREFIX = "@verb-audio:"
TENSES = ("past tense", "past participle")


def text(node: Tag) -> str:
    return " ".join(node.get_text(" ", strip=True).split())


def audio_key(urls: list[str]) -> str:
    """A separate resource namespace, identified by its ordered source URLs."""
    return AUDIO_PREFIX + hashlib.sha256(json.dumps(urls).encode()).hexdigest()


def parse_block(block: Tag) -> tuple[list[dict[str, Any]], list[str]]:
    forms, issues = [], []
    for span in block.select(":scope > .foreignTermText"):
        header = span.find_next_sibling("span")
        label = (
            text(header) if header and "foreignTermHeader" in (header.get("class") or ()) else ""
        )
        match = re.fullmatch(r"(past tense|past participle)(?:\s*\(\s*(BrE|AmE)\s*\))?", label)
        if not match or not text(span):
            issues.append("unknown_form_label")
            continue
        urls = []
        for sibling in span.next_siblings:
            if not isinstance(sibling, Tag):
                continue
            if "foreignTermText" in (sibling.get("class") or ()):
                break
            for icon in sibling.select("[data-audio-url]"):
                url = _recording_url(icon.get("data-audio-url"))
                if url:
                    urls.append(url)
        urls = sorted(dict.fromkeys(urls), key=lambda url: "/en-ame/" in url)
        dialect = match[2] or ""
        if not urls:
            issues.append("missing_recording")
        elif (dialect == "BrE" and all("/en-ame/" in url for url in urls)) or (
            dialect == "AmE" and all("/en-ame/" not in url for url in urls)
        ):
            issues.append("form_dialect_recording_accent_differ")
        forms.append({"text": text(span), "tense": match[1], "dialect": dialect, "urls": urls})
    if not forms:
        issues.append("empty_form_block")
    if {form["tense"] for form in forms} != set(TENSES):
        issues.append("partial_tenses")
    if len(forms) > 2:
        issues.append("alternative_or_dialect_forms")
    return forms, sorted(set(issues))


def meaning_sources(entries: list[Tag]) -> dict[int, dict[str, Any]]:
    """Keep the verb section distinct from later noun sections in the same entry."""
    if not any(entry.select_one(":scope > .vf") for entry in entries):
        return {}
    sources = {}
    for position, entry in enumerate(entries):
        identity = hashlib.sha256(str(entry).encode()).hexdigest()[:20] + f"-{position}"
        part, forms, issues = "", [], []
        for section, child in enumerate(entry.children):
            if not isinstance(child, Tag):
                continue
            classes = child.get("class") or ()
            if "partOfSpeechSectionHeader" in classes:
                part, forms, issues = text(child), [], []
            elif "vf" in classes:
                forms, issues = parse_block(child)
                if "czasownik" not in part.lower():
                    issues = sorted({*issues, "form_block_without_verb_section"})
            elif child.name == "ol" and "foreignToNativeMeanings" in classes:
                for index, li in enumerate(child.find_all("li", recursive=False)):
                    sources[id(li)] = {
                        "id": f"{identity}:{section}:{li.get('id') or index}",
                        "entry": identity,
                        "partOfSpeech": part,
                        "forms": forms if "czasownik" in part.lower() else [],
                        "issues": issues,
                    }
    return sources


def select_forms(groups: list, meanings: list | None = None) -> tuple[list[dict], list[str]]:
    """Resolve selected original translations; never trust client-supplied forms."""
    sources_by_id = {}
    by_translation: dict[str, list[dict]] = {}
    if meanings is not None:
        for meaning in meanings:
            source = meaning.get("source")
            if source:
                sources_by_id[source["id"]] = (source, meaning["translations"])
                for value in meaning["translations"]:
                    by_translation.setdefault(value, []).append(source)
    sets, issues = {}, []
    for group in groups:
        if not isinstance(group, list):
            continue
        for item in group:
            if not isinstance(item, dict) or not item.get("selected") or item.get("isBreak"):
                continue
            original = item.get("original", item.get("value"))
            if not isinstance(original, str):
                issues.append("selected_meaning_unresolved")
                continue
            if original == "<br>":
                continue
            if original != item.get("value"):
                issues.append("edited_translation_has_no_confirmed_meaning")
                continue
            source = item.get("source")
            source = source if isinstance(source, dict) else {}
            if meanings is not None:
                known = sources_by_id.get(source.get("id", ""))
                if known and original in known[1]:
                    source = known[0]
                else:
                    candidates = by_translation.get(original, [])
                    signatures = {
                        json.dumps(c.get("forms", []), sort_keys=True) for c in candidates
                    }
                    if len(signatures) != 1:
                        issues.append("selected_meaning_unresolved")
                        continue
                    source = candidates[0]
            forms = source.get("forms", [])
            if forms:
                sets[json.dumps(forms, sort_keys=True)] = forms
                issues.extend(source.get("issues", []))
    if len(sets) > 1:
        issues.append("conflicting_selected_conjugations")
        return [], sorted(set(issues))
    return next(iter(sets.values()), []), sorted(set(issues))


def restore_sources(groups: list, meanings: list) -> list:
    """Upgrade a retained draft by exact original strings, preserving all user edits."""
    by_text: dict[str, list[dict]] = {}
    by_id = {}
    for meaning in meanings:
        if source := meaning.get("source"):
            by_id[source["id"]] = source
            for value in meaning["translations"]:
                by_text.setdefault(value, []).append(source)
    restored = []
    for group in groups:
        row = []
        for item in group:
            value = dict(item)
            source = by_id.get((item.get("source") or {}).get("id", ""))
            candidates = by_text.get(item.get("original", ""), [])
            if not source and len(candidates) == 1:
                source = candidates[0]
            value.pop("source", None)
            if source:
                value["source"] = source
            row.append(value)
        restored.append(row)
    return restored


def form_audio_html(filename: str) -> str:
    """Keep form audio outside Anki's automatic [sound:…] playback queue."""
    if not re.fullmatch(r"verb-[a-f0-9]{64}\.mp3", filename):
        raise ValueError("Invalid verb recording filename")
    return (
        '<span class="verb-form-player">'
        f'<audio preload="none" src="{filename}"></audio>'
        '<button class="verb-form-play" type="button" title="Play pronunciation" '
        'aria-label="Play form pronunciation" '
        'onclick="var p=this.previousElementSibling;p.currentTime=0;p.play();return false;">'
        "&#9654;</button></span>"
    )


def _collapsed_forms(content: str) -> str:
    return (
        (
            '<details class="verb-forms-hint"><summary>past forms</summary>'
            f'<div class="verb-forms-hint-content">{content}</div></details>'
        )
        if content
        else ""
    )


def render_forms(forms: list[dict], audio=None) -> str:
    """Collapse the whole section; alternatives/dialect differences grid both tenses."""
    if not forms:
        return ""
    rows = []
    for tense in TENSES:
        applicable = [form for form in forms if form["tense"] == tense]
        british = list(dict.fromkeys(f["text"] for f in applicable if f["dialect"] != "AmE"))
        american = list(dict.fromkeys(f["text"] for f in applicable if f["dialect"] != "BrE"))
        rows.append((tense, applicable, british, american))

    def word_html(word, applicable):
        urls = sorted(
            dict.fromkeys(
                url for form in applicable if form["text"] == word for url in form["urls"]
            ),
            key=lambda url: "/en-ame/" in url,
        )
        return html.escape(word) + (audio(urls) if audio and urls else "")

    use_grid = any(
        len(set(british) | set(american)) > 1 or set(british) != set(american)
        for _, _, british, american in rows
    )
    if not use_grid:
        content = "<br>\n".join(
            f'<strong class="verb-form-label">{tense}:</strong> {word_html(british[0], applicable)}'
            for tense, applicable, british, _ in rows
            if british
        )
        return _collapsed_forms(content)

    rendered_rows = []
    for tense, applicable, british, american in rows:
        cells = []
        for words in (british, american):
            variants = "".join(
                f'<span class="verb-form-variant">{word_html(word, applicable)}</span>'
                for word in words
            )
            cells.append(f"<td>{variants}</td>")
        rendered_rows.append(
            f'<tr><th scope="row" class="verb-form-label">{tense}:</th>{"".join(cells)}</tr>'
        )
    return _collapsed_forms(
        '<table class="verb-forms-grid"><thead><tr><th scope="col">Dialect</th>'
        '<th scope="col">Br</th><th scope="col">Amer</th></tr></thead><tbody>'
        + "\n".join(rendered_rows)
        + "</tbody></table>"
    )


def recording_plans(content: str | bytes, query: str) -> list[dict]:
    raw = content.encode() if isinstance(content, str) else content
    selection = select_entries(BeautifulSoup(raw, "html.parser"), query, allow_unique=True)
    candidates: dict[str, dict] = {}
    for entry in selection.entries:
        for block in entry.select(":scope > .vf"):
            forms, _ = parse_block(block)
            groups: dict[tuple[str, str], list[str]] = {}
            for form in forms:
                groups.setdefault((form["text"], form["tense"]), []).extend(form["urls"])
            for (spelling, _tense), sources in groups.items():
                urls = sorted(
                    dict.fromkeys(sources),
                    key=lambda url: "/en-ame/" in url,
                )
                if urls:
                    plan = {
                        "htmlDigest": hashlib.sha256(raw).hexdigest(),
                        "urls": urls,
                        "discoveryVersion": DISCOVERY_VERSION,
                        "verbForm": {"query": query, "text": spelling},
                    }
                    candidates[audio_key(plan["urls"])] = plan
    return list(candidates.values())


def validate_plan_source(content: bytes, word: str, plan: dict) -> None:
    if hashlib.sha256(content).hexdigest() != plan["htmlDigest"]:
        raise ValueError("Audio-only transfer requires the original local HTML")
    if "verbForm" in plan:
        candidates = recording_plans(content, plan["verbForm"]["query"])
        if plan not in candidates or audio_key(plan["urls"]) != word:
            raise ValueError("Verb recording plan does not match locally advertised forms")
    else:
        from external_apis.diki_audio import discover_audio_urls

        if discover_audio_urls(content.decode("utf-8"), word) != plan["urls"]:
            raise ValueError("Audio-only transfer does not match locally discovered recordings")
