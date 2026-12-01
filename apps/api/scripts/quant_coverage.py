import argparse
import asyncio
from collections import defaultdict
from pathlib import Path

from sqlalchemy import select

from Quant.compute import METRICS, gather_inputs

try:
    from config.database import AsyncSessionLocal, engine
    from models import Company, Filings
except ModuleNotFoundError:
    from apps.api.config.database import AsyncSessionLocal, engine
    from apps.api.models import Company, Filings

engine.echo = False


API_ROOT = Path(__file__).resolve().parents[1]
METRIC_NAMES = tuple(METRICS)


def evaluate_metrics(facts, accession_number, report_date):
    inputs = gather_inputs(facts, accession_number, report_date.isoformat())
    results = {}

    for name, metric in METRICS.items():
        missing = [key for key in metric["required"] if inputs.get(key) is None]
        if missing:
            results[name] = (None, f"missing inputs: {', '.join(missing)}")
            continue

        values = {
            key: inputs[key]["value"] if inputs.get(key) is not None else None
            for key in metric["required"] + metric["optional"]
        }
        value = metric["fn"](values)
        if value is None:
            results[name] = (
                None,
                "not computable (e.g. zero or negative denominator)",
            )
        else:
            results[name] = (value, None)

    return results


def facts_path_for(stored_path):
    path = Path(stored_path)
    if not path.is_absolute():
        path = API_ROOT / path
    return path


def format_result(result):
    value, reason = result
    if reason:
        return f"SKIPPED: {reason}"
    return f"{value:.6g}"


async def coverage(tickers):
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Company.ticker, Filings)
            .join(Filings, Filings.company_id == Company.id)
            .where(
                Company.ticker.in_(tickers),
                Filings.form_type == "10-K",
                Filings.status.in_(("fetched", "parsed")),
            )
            .order_by(Company.ticker, Filings.report_date, Filings.accession_number)
        )
        records = result.all()

    filings_by_ticker = defaultdict(list)
    for ticker, filing in records:
        filings_by_ticker[ticker.upper()].append(filing)

    print("| Ticker | Accession | Report date | " + " | ".join(METRIC_NAMES) + " |")
    print("|---|---|---|" + "|".join("---" for _ in METRIC_NAMES) + "|")

    summaries = []
    for ticker in tickers:
        company_filings = filings_by_ticker.get(ticker.upper(), [])
        if not company_filings:
            summaries.append(
                f"{ticker.upper()}: no fetched 10-K filings; metric coverage not measured"
            )
            continue

        distinct_computed = set()
        per_filing_counts = []
        for filing in company_filings:
            if not filing.xbrl_path:
                results = {
                    name: (None, "missing XBRL facts path") for name in METRIC_NAMES
                }
            else:
                path = facts_path_for(filing.xbrl_path)
                if not path.is_file():
                    results = {
                        name: (None, f"facts file not found: {path}")
                        for name in METRIC_NAMES
                    }
                else:
                    from Quant.extraction import load_facts

                    facts = load_facts(path)
                    results = evaluate_metrics(
                        facts, filing.accession_number, filing.report_date
                    )

            computed_names = {
                name for name, (_, reason) in results.items() if reason is None
            }
            distinct_computed.update(computed_names)
            per_filing_counts.append(len(computed_names))
            cells = " | ".join(format_result(results[name]) for name in METRIC_NAMES)
            print(
                f"| {ticker.upper()} | {filing.accession_number} | "
                f"{filing.report_date.isoformat()} | {cells} |"
            )

        filing_count = len(company_filings)
        count_summary = ", ".join(
            f"{filing.accession_number}: {count}/6"
            for filing, count in zip(company_filings, per_filing_counts)
        )
        summaries.append(
            f"Summary {ticker.upper()}: {len(distinct_computed)}/6 metric types "
            f"computed across {filing_count} filing(s); per filing: {count_summary}"
        )

    print("\nSummary")
    for summary in summaries:
        print(summary)


async def run(tickers):
    try:
        await coverage(tickers)
    finally:
        await engine.dispose()


def main():
    parser = argparse.ArgumentParser(
        description="Report Quant metric coverage for fetched 10-K filings."
    )
    parser.add_argument("tickers", nargs="+", help="Company ticker symbols")
    args = parser.parse_args()
    asyncio.run(run([ticker.upper() for ticker in args.tickers]))


if __name__ == "__main__":
    main()
