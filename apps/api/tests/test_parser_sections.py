import hashlib

from Parser.client import clean_filing
from Parser.sections import split_sections, text_hash


def test_clean_filing_drops_page_numbers_and_scripts():
    html = """
    <html><head><style>body { font-family: serif; }</style></head>
    <body>
      <script>us-gaap:Revenues</script>
      <p>Table of Contents</p>
      <p>12</p>
      <p>Item 1. Business</p>
      <p>The company designs devices.</p>
    </body></html>
    """
    lines = clean_filing(html)
    assert lines == ["Item 1. Business", "The company designs devices."]


def test_split_sections_keeps_toc_in_preamble_and_separates_parts():
    lines = [
        "Apple Inc.",
        "Part I",
        "Item 1. | Financial Statements | 1",
        "Part II",
        "Item 1. | Legal Proceedings | 19",
        "PART I — FINANCIAL INFORMATION",
        "Item 1. Financial Statements",
        "Condensed consolidated statements follow.",
        "PART II — OTHER INFORMATION",
        "Item 1. Legal Proceedings",
        "The Company is subject to legal proceedings.",
    ]

    sections = split_sections(lines)

    assert [section.name for section in sections] == [
        "Preamble",
        "Part I Item 1. Financial Statements",
        "Part II Item 1. Legal Proceedings",
    ]
    assert sections[0].paragraphs == [
        "Apple Inc.",
        "Part I",
        "Item 1. | Financial Statements | 1",
        "Part II",
        "Item 1. | Legal Proceedings | 19",
    ]
    assert sections[1].paragraphs == ["Condensed consolidated statements follow."]
    assert sections[2].paragraphs == ["The Company is subject to legal proceedings."]


def test_running_headers_do_not_open_new_sections():
    lines = [
        "PART I. FINANCIAL INFORMATION",
        "ITEM 1. FINANCIAL STATEMENTS",
        "Income statements",
        "PART I",
        "Item 1",
        "Balance sheets",
        "ITEM 2. MANAGEMENT'S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION AND RESULTS OF OPERATIONS",
        "Revenue increased.",
    ]

    sections = split_sections(lines)

    assert [section.name for section in sections] == [
        "Part I Item 1. FINANCIAL STATEMENTS",
        "Part I Item 2. MANAGEMENT'S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION AND RESULTS OF OPERATIONS",
    ]
    assert sections[0].paragraphs == [
        "Income statements",
        "PART I",
        "Item 1",
        "Balance sheets",
    ]


def test_heading_without_space_after_the_period():
    sections = split_sections(
        [
            "PART I",
            "ITEM 1.BUSINESS",
            "The company sells advertising.",
            "ITEM 1A.RISK FACTORS",
            "Competition is intense.",
        ]
    )

    assert [section.name for section in sections] == [
        "Part I Item 1. BUSINESS",
        "Part I Item 1A. RISK FACTORS",
    ]


def test_repeated_item_heading_stays_in_the_open_section():
    sections = split_sections(
        [
            "Part I",
            "Item 1. Business",
            "Overview",
            "Item 1. Business",
            "More overview.",
        ]
    )

    assert len(sections) == 1
    assert sections[0].paragraphs == ["Overview", "Item 1. Business", "More overview."]


def test_paragraph_hash_is_sha256_of_the_text():
    assert text_hash("None.") == hashlib.sha256(b"None.").hexdigest()
