import argparse
import asyncio

from sqlalchemy import select

try:
    from config.database import AsyncSessionLocal, engine
    from diffing.store import DIFF_SECTIONS, diff_filing
    from models import Company, Filings, Section
except ModuleNotFoundError:
    from apps.api.config.database import AsyncSessionLocal, engine
    from apps.api.diffing.store import DIFF_SECTIONS, diff_filing
    from apps.api.models import Company, Filings, Section

engine.echo = False


async def run_for_ticker(ticker: str, form: str | None = None) -> list[dict]:
    summaries: list[dict] = []
    try:
        async with AsyncSessionLocal() as session:
            stmt = (
                select(Filings)
                .join(Company, Company.id == Filings.company_id)
                .where(
                    Company.ticker == ticker.upper(),
                    select(Section.id).where(Section.filing_id == Filings.id).exists(),
                )
                .order_by(Filings.form_type, Filings.report_date.asc())
            )
            if form:
                stmt = stmt.where(Filings.form_type == form)
            else:
                stmt = stmt.where(Filings.form_type.in_(("10-K", "10-Q")))

            filings = (await session.scalars(stmt)).all()
            if not filings:
                print(f"{ticker.upper()}: no parsed filings found")
                return summaries

            for filing in filings:
                label = f"{ticker.upper()} {filing.form_type} {filing.report_date} ({filing.accession_number})"
                for section_name in DIFF_SECTIONS:
                    counts = await diff_filing(session, filing, section_name)
                    if counts is None:
                        print(f"{label} | {section_name}: skipped (no prior filing or section)")
                        continue
                    print(
                        f"{label} | {section_name}: "
                        f"unchanged={counts['unchanged']}, modified={counts['modified']}, "
                        f"added={counts['added']}, removed={counts['removed']}"
                    )
                    summaries.append(
                        {
                            "filing_id": filing.id,
                            "report_date": filing.report_date,
                            "form_type": filing.form_type,
                            "section_name": section_name,
                            "counts": dict(counts),
                        }
                    )
    finally:
        await engine.dispose()
    return summaries


def main():
    parser = argparse.ArgumentParser(description="Compute and store paragraph diffs for a ticker.")
    parser.add_argument("ticker", help="Ticker symbol (e.g. AAPL)")
    parser.add_argument("form", nargs="?", choices=["10-K", "10-Q"], help="Optional form filter")
    args = parser.parse_args()
    asyncio.run(run_for_ticker(args.ticker, args.form))


if __name__ == "__main__":
    main()
