import argparse
import asyncio
import json

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

try:
    from config.database import AsyncSessionLocal
    from edgar_client import ingest_worker
    from edgar_client.filing import fetch_filings
    from edgar_client.ticker import load_companies
    from models.company import Company
    from models.filings import Filings
    from models.subscription import Subscription
    from Parser import run as parser_run
except ModuleNotFoundError:
    from apps.api.config.database import AsyncSessionLocal
    from apps.api.edgar_client import ingest_worker
    from apps.api.edgar_client.filing import fetch_filings
    from apps.api.edgar_client.ticker import load_companies
    from apps.api.models.company import Company
    from apps.api.models.filings import Filings
    from apps.api.models.subscription import Subscription
    from apps.api.Parser import run as parser_run


def _dedupe_tickers(tickers: list[str]) -> list[str]:
    seen = set()
    ordered = []
    for raw in tickers:
        cleaned = raw.strip().upper()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            ordered.append(cleaned)
    return ordered


async def resolve_tickers(
    session: AsyncSession,
    tickers: list[str] | None,
) -> list[str]:
    """Use explicit tickers or fall back to subscribed / previously ingested companies."""
    if tickers:
        return _dedupe_tickers(tickers)

    sub_rows = (
        await session.scalars(
            select(Company.ticker)
            .join(Subscription, Subscription.company_id == Company.id)
            .distinct()
        )
    ).all()
    filing_rows = (
        await session.scalars(
            select(Company.ticker)
            .join(Filings, Filings.company_id == Company.id)
            .distinct()
        )
    ).all()
    return _dedupe_tickers([*sub_rows, *filing_rows])


async def detect_stage(
    tickers: list[str] | None = None,
    *,
    include_older: bool = False,
    n_10k: int | None = 3,
    n_10q: int | None = 4,
    session_factory=AsyncSessionLocal,
) -> dict:
    companies_loaded = 0
    filings_matched = 0
    per_ticker: dict[str, int] = {}
    errors: list[dict] = []

    async with session_factory() as session:
        count = await session.scalar(select(func.count()).select_from(Company))
        if count == 0:
            companies_loaded = await load_companies(session)

        target_tickers = await resolve_tickers(session, tickers)
        for ticker in target_tickers:
            try:
                matched = await fetch_filings(
                    session,
                    ticker,
                    include_older=include_older,
                    n_10k=n_10k,
                    n_10q=n_10q,
                )
                per_ticker[ticker] = matched
                filings_matched += matched
                print(f"Detected {ticker}: {matched} filing(s) matched")
            except Exception as e:
                await session.rollback()
                errors.append({"ticker": ticker, "error": str(e)[:500]})
                print(f"FAILED detect {ticker}: {e}")

    return {
        "tickers": target_tickers,
        "companies_loaded": companies_loaded,
        "filings_matched": filings_matched,
        "per_ticker": per_ticker,
        "errors": errors,
    }


async def run_pipeline(
    tickers: list[str] | None = None,
    *,
    include_older: bool = False,
    n_10k: int | None = 3,
    n_10q: int | None = 4,
    fetch_limit: int | None = None,
    parse_limit: int | None = None,
    retry_failed: bool = False,
    stale_minutes: int | None = 30,
    skip_detect: bool = False,
    skip_fetch: bool = False,
    skip_parse: bool = False,
    session_factory=AsyncSessionLocal,
) -> dict:
    """Run detect -> fetch -> parse end-to-end and return per-stage summaries."""
    detect_report = (
        {"skipped": True}
        if skip_detect
        else await detect_stage(
            tickers,
            include_older=include_older,
            n_10k=n_10k,
            n_10q=n_10q,
            session_factory=session_factory,
        )
    )
    fetch_report = (
        {"skipped": True}
        if skip_fetch
        else await ingest_worker.run(
            limit=fetch_limit,
            stale_minutes=stale_minutes,
            retry_failed=retry_failed,
            session_factory=session_factory,
        )
    )
    parse_report = (
        {"skipped": True}
        if skip_parse
        else await parser_run.run(
            limit=parse_limit,
            stale_minutes=stale_minutes,
            retry_failed=retry_failed,
            session_factory=session_factory,
        )
    )
    return {
        "detect": detect_report,
        "fetch": fetch_report,
        "parse": parse_report,
    }


async def run_watch(interval_seconds: int, **kwargs) -> None:
    while True:
        report = await run_pipeline(**kwargs)
        print(json.dumps(report, indent=2))
        await asyncio.sleep(interval_seconds)


def main():
    parser = argparse.ArgumentParser(
        description="Run the SEC filing detect -> fetch -> parse pipeline."
    )
    parser.add_argument("tickers", nargs="*", help="Optional ticker symbols (e.g. AAPL MSFT)")
    parser.add_argument("--include-older", action="store_true", help="Include older SEC submission files")
    parser.add_argument("--n-10k", type=int, default=3, help="Max 10-K filings per ticker")
    parser.add_argument("--n-10q", type=int, default=4, help="Max 10-Q filings per ticker")
    parser.add_argument("--fetch-limit", type=int, default=None, help="Max filings to fetch this run")
    parser.add_argument("--parse-limit", type=int, default=None, help="Max filings to parse this run")
    parser.add_argument("--retry-failed", action="store_true", help="Requeue failed filings before running")
    parser.add_argument("--stale-minutes", type=int, default=30, help="Reset in-progress rows older than N minutes")
    parser.add_argument("--skip-detect", action="store_true", help="Skip the detect stage")
    parser.add_argument("--skip-fetch", action="store_true", help="Skip the fetch stage")
    parser.add_argument("--skip-parse", action="store_true", help="Skip the parse stage")
    parser.add_argument("--watch", action="store_true", help="Poll continuously on an interval")
    parser.add_argument("--interval", type=int, default=300, help="Polling interval in seconds for --watch")
    args = parser.parse_args()

    run_kwargs = dict(
        tickers=args.tickers or None,
        include_older=args.include_older,
        n_10k=args.n_10k,
        n_10q=args.n_10q,
        fetch_limit=args.fetch_limit,
        parse_limit=args.parse_limit,
        retry_failed=args.retry_failed,
        stale_minutes=args.stale_minutes,
        skip_detect=args.skip_detect,
        skip_fetch=args.skip_fetch,
        skip_parse=args.skip_parse,
    )
    if args.watch:
        asyncio.run(run_watch(args.interval, **run_kwargs))
    else:
        report = asyncio.run(run_pipeline(**run_kwargs))
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
