import argparse
import asyncio
import json

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

try:
    from config.database import AsyncSessionLocal
    from edgar_client.client import get_json, get_text
    from edgar_client.storage import save_text
    from models.company import Company
    from models.filings import Filings
    from pipeline_utils import (
        claim_next_filing,
        mark_filing_failed,
        requeue_stale_filings,
        utcnow_naive,
    )
except ModuleNotFoundError:
    from apps.api.config.database import AsyncSessionLocal
    from apps.api.edgar_client.client import get_json, get_text
    from apps.api.edgar_client.storage import save_text
    from apps.api.models.company import Company
    from apps.api.models.filings import Filings
    from apps.api.pipeline_utils import (
        claim_next_filing,
        mark_filing_failed,
        requeue_stale_filings,
        utcnow_naive,
    )

_facts_cache = {}   # one XBRL download per company per run


async def claim_filing(
    session: AsyncSession,
    *,
    ticker: str | None = None,
    form_type: str | None = None,
) -> Filings | None:
    """Pick one 'detected' filing and mark it 'fetching' so no one else takes it."""
    if ticker is None and form_type is None:
        return await claim_next_filing(session, "detected", "fetching")

    stmt = select(Filings).where(Filings.status == "detected")
    if ticker is not None:
        stmt = stmt.join(Company, Company.id == Filings.company_id).where(
            Company.ticker == ticker.upper()
        )
    if form_type is not None:
        stmt = stmt.where(Filings.form_type == form_type)
    stmt = stmt.order_by(Filings.filing_date.desc()).limit(1).with_for_update(skip_locked=True)

    filing = (await session.execute(stmt)).scalar_one_or_none()
    if filing:
        filing.status = "fetching"
        filing.updated_at = utcnow_naive()
        await session.commit()
    return filing


async def requeue_failed_fetches(session: AsyncSession) -> int:
    """Reset failed filings that never finished fetching back to 'detected'."""
    stmt = (
        update(Filings)
        .where(Filings.status == "failed", Filings.raw_html_path.is_(None))
        .values(status="detected", error=None, updated_at=utcnow_naive())
    )
    result = await session.execute(stmt)
    await session.commit()
    return result.rowcount or 0


def filing_url(cik: str, accession: str, document: str) -> str:
    return (
        f"https://www.sec.gov/Archives/edgar/data/"
        f"{int(cik)}/{accession.replace('-', '')}/{document}"
    )


async def process(session: AsyncSession, filing: Filings):
    company = await session.get(Company, filing.company_id)
    if not company:
        raise ValueError(f"Company ID {filing.company_id} not found")

    # 1. Download HTML and XBRL facts
    html = get_text(
        filing_url(company.cik, filing.accession_number, filing.primary_document)
    )
    if company.cik not in _facts_cache:
        _facts_cache[company.cik] = get_json(
            f"https://data.sec.gov/api/xbrl/companyfacts/CIK{company.cik}.json"
        )

    # 2. Save files locally
    html_path = save_text(
        f"filings/{company.cik}/{filing.accession_number}/{filing.primary_document}",
        html,
    )
    xbrl_path = save_text(
        f"facts/{company.cik}.json", json.dumps(_facts_cache[company.cik])
    )

    # 3. Update the database
    filing.raw_html_path = html_path
    filing.xbrl_path = xbrl_path
    filing.status = "fetched"
    filing.error = None
    filing.updated_at = utcnow_naive()
    await session.commit()


async def run(
    limit: int | None = None,
    *,
    ticker: str | None = None,
    form_type: str | None = None,
    stale_minutes: int | None = 30,
    retry_failed: bool = False,
    session_factory=AsyncSessionLocal,
) -> dict:
    _facts_cache.clear()
    fetched = 0
    failed = 0
    requeued = 0
    errors: list[dict] = []

    async with session_factory() as session:
        requeued += await requeue_stale_filings(
            session, "fetching", "detected", stale_minutes
        )
        if retry_failed:
            requeued += await requeue_failed_fetches(session)

        while True:
            if limit is not None and fetched >= limit:
                print(f"Reached batch limit of {limit} filings.")
                break

            filing = await claim_filing(session, ticker=ticker, form_type=form_type)
            if filing is None:
                print("No more detected filings.")
                break

            filing_id = filing.id
            accession = filing.accession_number
            form = filing.form_type

            try:
                await process(session, filing)
                fetched += 1
                print(f"Fetched {accession} ({form})")
            except Exception as e:
                await session.rollback()
                await mark_filing_failed(session, filing_id, str(e))
                failed += 1
                errors.append({"accession_number": accession, "error": str(e)[:500]})
                print(f"FAILED {accession}: {e}")

    return {
        "fetched": fetched,
        "failed": failed,
        "requeued": requeued,
        "errors": errors,
    }


def main():
    parser = argparse.ArgumentParser(description="Fetch detected SEC filings.")
    parser.add_argument("--ticker", help="Optional ticker filter (e.g. AAPL)")
    parser.add_argument("--form", choices=["10-K", "10-Q"], help="Optional form filter")
    parser.add_argument("--limit", type=int, default=None, help="Max filings to fetch")
    parser.add_argument("--retry-failed", action="store_true", help="Retry failed fetches")
    args = parser.parse_args()
    asyncio.run(
        run(
            limit=args.limit,
            ticker=args.ticker,
            form_type=args.form,
            retry_failed=args.retry_failed,
        )
    )


if __name__ == "__main__":
    main()
