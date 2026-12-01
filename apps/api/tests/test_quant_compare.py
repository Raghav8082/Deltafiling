import asyncio
from datetime import date
from types import SimpleNamespace

import pytest

from Quant.compare import THRESHOLDS, build_changes, compare_filing, compute_change


class FakeResult:
    def __init__(self, rows):
        self.rows = rows

    def first(self):
        return self.rows[0] if self.rows else None

    def all(self):
        return self.rows


class FakeSession:
    def __init__(self, results):
        self.results = iter(results)
        self.added = []
        self.committed = False

    async def scalars(self, statement):
        return next(self.results)

    def add(self, instance):
        self.added.append(instance)

    async def commit(self):
        self.committed = True


def test_absolute_and_relative_changes():
    absolute, absolute_reason = compute_change("abs", 0.42, 0.40)
    relative, relative_reason = compute_change("rel", 120, 100)

    assert absolute == pytest.approx(0.02)
    assert absolute_reason is None
    assert relative == pytest.approx(0.2)
    assert relative_reason is None
    assert compute_change("rel", 1, 0) == (None, "prior value is zero")
    assert THRESHOLDS["debt_to_equity"] == ("rel", 0.25)


def test_unsupported_change_type_fails_explicitly():
    with pytest.raises(ValueError):
        compute_change("unknown", 1, 0)


def test_build_changes_applies_thresholds_and_flags_sign_flip():
    rows = build_changes(
        "current-id",
        "prior-id",
        {
            "gross_margin": 0.45,
            "revenue_growth": 0.08,
            "free_cash_flow": -10,
        },
        {
            "gross_margin": 0.40,
            "revenue_growth": 0.02,
            "free_cash_flow": 10,
        },
    )
    by_name = {row["name"]: row for row in rows}

    assert by_name["gross_margin"]["flagged"]
    assert not by_name["revenue_growth"]["flagged"]
    assert by_name["free_cash_flow"]["flagged"]
    assert by_name["free_cash_flow"]["reason"] == "sign flip"
    assert by_name["free_cash_flow"]["direction"] == "down"


def test_free_cash_flow_zero_to_negative_is_flagged():
    rows = build_changes(
        "current-id",
        "prior-id",
        {"free_cash_flow": -10},
        {"free_cash_flow": 0},
    )

    assert len(rows) == 1
    assert rows[0]["flagged"]
    assert rows[0]["change"] is None
    assert rows[0]["reason"] == "sign flip"
    assert rows[0]["direction"] == "down"


def test_compare_filing_inserts_rows_without_conflict_constraint():
    prior = SimpleNamespace(id="prior-id")
    filing = SimpleNamespace(
        id="current-id",
        company_id="company-id",
        form_type="10-K",
        report_date=date(2025, 12, 31),
    )
    session = FakeSession(
        [
            FakeResult([prior]),
            FakeResult([SimpleNamespace(name="gross_margin", value=0.45)]),
            FakeResult([SimpleNamespace(name="gross_margin", value=0.40)]),
            FakeResult([]),
        ]
    )

    count = asyncio.run(compare_filing(session, filing))

    assert count == 1
    assert session.committed
    assert len(session.added) == 1
    assert session.added[0].name == "gross_margin"
    assert session.added[0].change == pytest.approx(0.05)


def test_compare_filing_updates_existing_rows():
    prior = SimpleNamespace(id="prior-id")
    filing = SimpleNamespace(
        id="current-id",
        company_id="company-id",
        form_type="10-K",
        report_date=date(2025, 12, 31),
    )
    existing = SimpleNamespace(name="gross_margin")
    session = FakeSession(
        [
            FakeResult([prior]),
            FakeResult([SimpleNamespace(name="gross_margin", value=0.45)]),
            FakeResult([SimpleNamespace(name="gross_margin", value=0.40)]),
            FakeResult([existing]),
        ]
    )

    count = asyncio.run(compare_filing(session, filing))

    assert count == 1
    assert session.committed
    assert not session.added
    assert existing.change == pytest.approx(0.05)
    assert existing.flagged


def test_first_filing_does_not_write_changes():
    filing = SimpleNamespace(
        id="current-id",
        company_id="company-id",
        form_type="10-K",
        report_date=date(2025, 12, 31),
    )
    session = FakeSession([FakeResult([])])

    count = asyncio.run(compare_filing(session, filing))

    assert count == 0
    assert not session.committed
    assert not session.added
