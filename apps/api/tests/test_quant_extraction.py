from datetime import date

from Quant.compute import _debt_to_equity
from Quant.extraction import get_flow


def facts_with_points(concept, points):
    return {
        "facts": {
            "us-gaap": {
                concept: {
                    "units": {
                        "USD": points,
                    },
                },
            },
        },
    }


def test_get_flow_matches_june_fiscal_year_end():
    accession = "0000000001-25-000001"
    facts = facts_with_points(
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        [
            {
                "accn": accession,
                "start": "2024-07-01",
                "end": "2025-06-30",
                "val": 1234,
            }
        ],
    )

    result = get_flow(
        facts,
        ["RevenueFromContractWithCustomerExcludingAssessedTax"],
        accession,
        "2025-06-30",
        350,
        380,
    )

    assert result["value"] == 1234
    assert result["start"] == "2024-07-01"
    assert date.fromisoformat(result["end"]) == date(2025, 6, 30)


def test_get_flow_ignores_quarter_length_point_with_annual_end_date():
    accession = "0000000001-25-000001"
    concept = "RevenueFromContractWithCustomerExcludingAssessedTax"
    facts = facts_with_points(
        concept,
        [
            {
                "accn": accession,
                "start": "2025-04-01",
                "end": "2025-06-30",
                "val": 300,
            },
            {
                "accn": accession,
                "start": "2024-07-01",
                "end": "2025-06-30",
                "val": 1200,
            },
        ],
    )

    result = get_flow(facts, [concept], accession, "2025-06-30", 350, 380)

    assert result["value"] == 1200
    assert result["start"] == "2024-07-01"


def test_get_flow_does_not_use_value_from_earlier_accession():
    concept = "RevenueFromContractWithCustomerExcludingAssessedTax"
    facts = facts_with_points(
        concept,
        [
            {
                "accn": "0000000001-24-000001",
                "start": "2023-07-01",
                "end": "2024-06-30",
                "val": 900,
            }
        ],
    )

    result = get_flow(
        facts,
        [concept],
        "0000000001-25-000001",
        "2024-06-30",
        350,
        380,
    )

    assert result is None


def test_debt_to_equity_returns_none_for_negative_equity():
    assert _debt_to_equity(
        {
            "long_term_debt": 100,
            "short_term_debt": 10,
            "equity": -5,
        }
    ) is None


def test_missing_short_term_debt_is_not_replaced_with_zero():
    from Quant.compute import METRICS

    debt_metric = METRICS["debt_to_equity"]

    assert "short_term_debt" in debt_metric["required"]
    assert not debt_metric["optional"]
