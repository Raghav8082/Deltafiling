import re
import sys
import warnings
from pathlib import Path
from bs4 import BeautifulSoup, NavigableString, XMLParsedAsHTMLWarning

BLOCK_TAGS = ["p", "div", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5",
              "h6", "table", "section", "center", "blockquote"]

PAGE_NUM = re.compile(r"^(page\s+)?\d{1,3}(\s+of\s+\d{1,3})?$", re.I)
RUNNING_FOOTER = re.compile(r"form\s+10-[kq]\b.*\b\d{1,3}$", re.I)
INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\ufeff"), None)


def _is_junk(line: str) -> bool:
    low = line.lower()
    if low == "table of contents":
        return True
    if PAGE_NUM.match(line):
        return True
    if len(line) < 100 and RUNNING_FOOTER.search(line):
        return True
    return False


def clean_filing(html: str) -> list[str]:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
        soup = BeautifulSoup(html, "lxml")

    # 1. Remove things that are never text we want
    for t in soup(["script", "style", "head"]):
        t.decompose()
    for t in soup.find_all("ix:header"):
        t.decompose()
    for t in soup.find_all(style=re.compile(r"display\s*:\s*none", re.I)):
        if not getattr(t, "decomposed", False):
            t.decompose()

    # 2. Inline XBRL tags: keep the text, drop the tag
    for t in soup.find_all(lambda tag: tag.name and tag.name.startswith("ix:")):
        t.unwrap()

    # 3. Tables: one line per row, cells joined by " | " (inner tables first)
    for tr in reversed(soup.find_all("tr")):
        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
        cells = [c for c in cells if c]
        tr.replace_with(NavigableString("\n" + " | ".join(cells) + "\n"))

    # 4. Line breaks only around block tags
    for br in soup.find_all("br"):
        br.replace_with(NavigableString("\n"))
    for t in soup.find_all(BLOCK_TAGS):
        t.insert_before(NavigableString("\n"))
        t.insert_after(NavigableString("\n"))

    # 5. Turn into lines, normalize whitespace, drop junk
    text = soup.get_text()
    lines = []
    for raw in text.split("\n"):
        line = raw.replace("\xa0", " ").translate(INVISIBLE)
        line = re.sub(r"\s+", " ", line).strip()
        if not line or _is_junk(line):
            continue
        lines.append(line)
    return lines


if __name__ == "__main__":
    path = sys.argv[1]
    lines = clean_filing(Path(path).read_text(encoding="utf-8", errors="replace"))
    print(f"{len(lines)} lines, longest {max(map(len, lines))} chars\n")
    print("--- first 25 lines ---")
    for l in lines[:25]:
        print(l[:120])
    print("\n--- lines mentioning 'item 1a' ---")
    for i, l in enumerate(lines):
        if "item 1a" in l.lower():
            print(i, l[:100])
    leaks = [l for l in lines if "font-family" in l or l.startswith("{") or "us-gaap:" in l]
    print(f"\ncss/xbrl leak lines: {len(leaks)}")