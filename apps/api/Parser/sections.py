import hashlib
import re
from dataclasses import dataclass, field

MAX_HEADING_CHARS = 180

ITEM_HEADING = re.compile(
    r"^item\s+(\d{1,2}[a-c]?)\.?\s*([A-Za-z\[].*)$",
    re.I,
)
PART_LINE = re.compile(
    r"^part\s+([ivx]+)\b(?:\s*[\.\u2014\-]+\s*|\s+)?(.*)$",
    re.I,
)
HAS_LETTER = re.compile(r"[A-Za-z]")


@dataclass
class ParsedSection:
    name: str
    paragraphs: list[str] = field(default_factory=list)


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _item_heading(line: str):
    if " | " in line or len(line) > MAX_HEADING_CHARS:
        return None
    match = ITEM_HEADING.match(line)
    if not match:
        return None
    number = match.group(1).upper()
    title = re.sub(r"\s+", " ", match.group(2)).strip(" .")
    if not title:
        return None
    return number, title


def _part_marker(line: str):
    if " | " in line or len(line) > MAX_HEADING_CHARS:
        return None
    match = PART_LINE.match(line)
    if not match:
        return None
    rest = re.sub(r"\s+", " ", match.group(2) or "").strip(" .")
    return match.group(1).upper(), rest


def split_sections(lines: list[str]) -> list[ParsedSection]:
    """Split cleaned filing lines into Part/Item sections.

    Table-of-contents rows keep the flattened " | " separators and stay in
    Preamble. A repeated running header such as "Item 1" has no title, so it
    stays inside the current section. The same Part and Item number is opened
    once; a later copy of that heading is body text.
    """
    sections: list[ParsedSection] = []
    current: ParsedSection | None = None
    part = None
    seen: set[tuple[str | None, str]] = set()

    def start(name: str) -> None:
        nonlocal current
        current = ParsedSection(name=name)
        sections.append(current)

    index = 0
    while index < len(lines):
        line = lines[index]
        part_info = _part_marker(line)
        if part_info:
            roman, rest = part_info
            rest_item = _item_heading(rest) if rest else None
            nxt = lines[index + 1] if index + 1 < len(lines) else ""
            titled = bool(HAS_LETTER.search(rest)) and rest_item is None
            if rest_item or titled or _item_heading(nxt):
                part = roman
                if rest_item:
                    number, title = rest_item
                    key = (part, number)
                    if key not in seen:
                        seen.add(key)
                        start(f"Part {part} Item {number}. {title}")
                        index += 1
                        continue
                else:
                    index += 1
                    continue

        item = _item_heading(line)
        if item:
            number, title = item
            key = (part, number)
            if key not in seen:
                seen.add(key)
                prefix = f"Part {part} " if part else ""
                start(f"{prefix}Item {number}. {title}")
                index += 1
                continue

        if current is None:
            start("Preamble")
        current.paragraphs.append(line)
        index += 1

    return [section for section in sections if section.paragraphs or section.name != "Preamble"]
