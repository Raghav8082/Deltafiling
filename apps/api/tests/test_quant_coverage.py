from datetime import date

from scripts.quant_coverage import evaluate_metrics, format_result


def test_missing_metric_inputs_are_reported_not_imputed():
    results = evaluate_metrics({}, "0000000001-25-000001", date(2025, 6, 30))

    assert results["gross_margin"] == (
        None,
        "missing inputs: revenue, cost_of_revenue",
    )
    assert results["debt_to_equity"] == (
        None,
        "missing inputs: long_term_debt, short_term_debt, equity",
    )
    assert format_result(results["gross_margin"]).startswith("SKIPPED:")


def test_missing_required_debt_does_not_produce_a_value():
    accession = "0000000001-25-000001"
    report_end = "2025-06-30"

    def instant(value):
        return {
            "accn": accession,
            "end": report_end,
            "val": value,
        }

    facts = {
        "facts": {
            "us-gaap": {
                "LongTermDebtNoncurrent": {
                    "units": {"USD": [instant(100)]}
                },
                "StockholdersEquity": {
                    "units": {"USD": [instant(50)]}
                },
            }
        }
    }

    results = evaluate_metrics(facts, accession, date(2025, 6, 30))

    assert results["debt_to_equity"] == (
        None,
        "missing inputs: short_term_debt",
    )
