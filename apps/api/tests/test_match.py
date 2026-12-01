from diffing.match import match_paragraphs, check_invariants

A = "The Company depends on a limited number of suppliers for key components used in its products."
B = "Changes in tax laws and rates could materially affect the Company's effective tax rate."
C = "The Company is subject to various legal proceedings and claims in the ordinary course."
X = "Quarterly cash dividends are declared at the discretion of the board of directors."
Y = "An earthquake near a manufacturing site in Asia could interrupt production for months."


def labels(r):
    return [x["change_type"] for x in r]


def test_identical():
    r = match_paragraphs([A, B, C], [A, B, C])
    assert labels(r) == ["unchanged"] * 3


def test_modified():
    r = match_paragraphs([A, B, C], [A, B + " This risk has increased.", C])
    assert labels(r) == ["unchanged", "modified", "unchanged"]


def test_added_and_removed():
    r = match_paragraphs([A, X, C], [A, Y, C])
    assert sorted(labels(r)) == ["added", "removed", "unchanged", "unchanged"]


def test_duplicates_are_paired_not_lost():
    old, new = [A, A, B], [A, B, A]
    r = match_paragraphs(old, new)
    check_invariants(r, len(old), len(new))
    assert labels(r).count("unchanged") == 3


def test_moved_paragraph_is_still_unchanged():
    old, new = [A, B, C], [C, A, B]
    r = match_paragraphs(old, new)
    check_invariants(r, 3, 3)
    assert labels(r) == ["unchanged"] * 3


def test_empty_sides():
    assert labels(match_paragraphs([], [A])) == ["added"]
    assert labels(match_paragraphs([A], [])) == ["removed"]