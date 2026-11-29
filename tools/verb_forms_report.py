"""Read-only report of verb-form edge cases in the retained local HTML snapshot."""

import json
from collections import Counter

from bs4 import BeautifulSoup

from backend.settings import diki_cache_directory, load_environment
from external_apis.diki_page import english_entries, headwords
from external_apis.diki_verb_forms import parse_block, render_forms


def report(directory):
    counts = Counter()
    cases = {}
    for path in sorted(directory.glob("*.html")):
        counts["htmlFiles"] += 1
        raw = path.read_bytes()
        if b"Formy nieregularne:" not in raw and b'class="vf"' not in raw:
            continue
        soup = BeautifulSoup(raw, "html.parser")
        query_node = soup.select_one('input[name="q"]')
        query = query_node.get("value") if query_node else None
        for entry in english_entries(soup):
            for block in entry.select(":scope > .vf"):
                forms, issues = parse_block(block)
                counts["formBlocks"] += 1
                item = {
                    "headwords": headwords(entry),
                    "forms": forms,
                    "issues": issues,
                    "rendered": render_forms(forms),
                }
                key = json.dumps(item, sort_keys=True)
                cases.setdefault(key, {**item, "file": path.name, "query": query})
    return {"counts": dict(counts), "uniqueCases": len(cases), "cases": list(cases.values())}


def main():
    load_environment()
    print(json.dumps(report(diki_cache_directory() / "html"), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
