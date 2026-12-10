"""Meaning-linked, safely escaped Diki example-sentence field rendering."""

import html
import re

from bs4 import BeautifulSoup

_PLACEHOLDERS = {
    "sb",
    "sb's",
    "somebody",
    "somebody's",
    "someone",
    "someone's",
    "sth",
    "sth's",
    "something",
    "something's",
}
_PHRASAL_PARTICLES = {
    "about",
    "after",
    "around",
    "away",
    "back",
    "down",
    "in",
    "off",
    "on",
    "out",
    "over",
    "through",
    "up",
}


def _regular_forms(word, *, plural_only=False):
    """Return exact, plural, -ing and -ed spellings for one lexical head."""
    forms = [word]
    lower = word.lower()
    consonant_y = len(lower) > 1 and lower.endswith("y") and lower[-2] not in "aeiou"
    if consonant_y:
        plural = word[:-1] + "ies"
    elif lower.endswith(("s", "x", "z", "ch", "sh")):
        plural = word + "es"
    else:
        plural = word + "s"
    forms.append(plural)

    if plural_only:
        return list(dict.fromkeys(forms))

    if lower.endswith("ie"):
        forms.append(word[:-2] + "ying")
    elif lower.endswith("e") and not lower.endswith(("ee", "ye", "oe")):
        forms.append(word[:-1] + "ing")
    elif _is_cvc(lower):
        forms.append(word + word[-1] + "ing")
    else:
        forms.append(word + "ing")

    if consonant_y:
        forms.append(word[:-1] + "ied")
    elif lower.endswith("e"):
        forms.append(word + "d")
    elif _is_cvc(lower):
        forms.append(word + word[-1] + "ed")
    else:
        forms.append(word + "ed")
    return list(dict.fromkeys(form for form in forms if form))


def _headword_forms(headword):
    """Inflect the first lexical word in recognizable phrases, not phrase endings."""
    words = headword.split()
    if len(words) == 1:
        return _regular_forms(headword)
    if "of" in words:
        # Keep the whole complement fixed: "nuggets of wisdom", never "wisdoms".
        inflected = _regular_forms(words[0], plural_only=True)
    elif any(word.casefold() in _PLACEHOLDERS for word in words) or (
        len(words) > 1 and words[1].casefold() in _PHRASAL_PARTICLES
    ):
        inflected = _regular_forms(words[0])
    else:
        return [headword]
    return list(dict.fromkeys(" ".join([form, *words[1:]]) for form in inflected))


def _is_cvc(word):
    """Whether a final consonant-vowel-consonant can take a doubled suffix."""
    return (
        len(word) >= 3
        and word[-1] not in "aeiouwxy"
        and word[-2] in "aeiou"
        and word[-3] not in "aeiou"
    )


def _phrase_regex(form):
    """Match a phrase but bold only its inflected lexical head."""
    words = form.split()
    head = re.escape(words[0])
    suffix = ""
    for word in words[1:]:
        if word.casefold() in _PLACEHOLDERS:
            # Placeholders may be absent from examples or realized as a short
            # pronoun/object phrase; all surrounding phrase words stay anchored.
            suffix += r"(?:\s+[\w'-]+(?:\s+[\w'-]+){0,3})?"
        else:
            suffix += r"\s+" + re.escape(word)
    if not suffix:
        return r"(?<![\w'-])" + head + r"(?![\w'-])"
    return r"(?<![\w'-])" + head + r"(?=" + suffix + r"(?![\w'-]))"


def _escape_text(value):
    """Escape text between HTML tags, where quotes can remain literal."""
    return html.escape(value, quote=False)


def _bold_headword(english, headwords):
    """Try primary then Diki alternative headwords and their regular inflections."""
    for headword, case_sensitive in headwords:
        for form in _headword_forms(headword):
            pattern = re.compile(
                _phrase_regex(form),
                0 if case_sensitive else re.IGNORECASE,
            )
            matches = list(pattern.finditer(english))
            if matches:
                parts = []
                end = 0
                for match in matches:
                    parts.append(_escape_text(english[end : match.start()]))
                    parts.append(f"<b>{_escape_text(match.group(0))}</b>")
                    end = match.end()
                parts.append(_escape_text(english[end:]))
                return "".join(parts)
    return _escape_text(english)


def render_candidate(word, rows, matching_headwords=()):
    """Render one first example per selected meaning row."""
    blocks = []
    primary_case_sensitive = next(
        (
            item.get("caseSensitive", False)
            for item in matching_headwords
            if isinstance(item, dict) and item.get("word") == word
        ),
        False,
    )
    headwords = [(word, primary_case_sensitive)]
    headwords.extend(
        (item["word"], item.get("caseSensitive", False))
        for item in matching_headwords
        if isinstance(item, dict) and isinstance(item.get("word"), str)
    )
    unique_headwords = []
    seen_headwords = set()
    for headword, case_sensitive in headwords:
        identity = (headword if case_sensitive else headword.casefold(), case_sensitive)
        if identity not in seen_headwords:
            seen_headwords.add(identity)
            unique_headwords.append((headword, case_sensitive))

    for meaning, translations in rows:
        examples = meaning.get("examples", [])
        if not examples:
            continue
        example = examples[0]
        english = example.get("english", "").strip()
        if not english:
            continue
        polish = example.get("polish", "").strip()
        block = (
            '<div><b style="color:#a9c9ad;">'
            + _escape_text(", ".join(translations))
            + '</b><br><span style="color:#a9bfe0;">'
            + _bold_headword(english, unique_headwords)
            + "</span>"
        )
        if polish:
            block += '<br><i style="color:#ffffff;">' + _escape_text(polish) + "</i>"
        blocks.append(block + "</div>")
    return '<div style="font-size:66.666%;">' + "<br>".join(blocks) + "</div>" if blocks else ""


def unbolded_english_rows(candidate_html):
    """Count example rows where the headword could not be emphasized."""
    soup = BeautifulSoup(candidate_html, "html.parser")
    return sum(
        1 for sentence in soup.select('span[style*="#a9bfe0"]') if sentence.find("b") is None
    )
