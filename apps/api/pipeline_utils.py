from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

try:
    from models.filings import Filings
except ModuleNotFoundError:
    from apps.api.models.filings import Filings


def utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def claim_next_filing(
    session: AsyncSession,
    from_status: str,
    to_status: str,
) -> Filings | None:
    """Atomically claim the newest filing in `from_status` and transition it to `to_status`."""
    stmt = (
        select(Filings)
        .where(Filings.status == from_status)
        .order_by(Filings.filing_date.desc())
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    filing = (await session.execute(stmt)).scalar_one_or_none()
    if filing:
        filing.status = to_status
        filing.updated_at = utcnow_naive()
        await session.commit()
    return filing


async def mark_filing_failed(
    session: AsyncSession,
    filing_id,
    error: str,
) -> None:
    """Persist failure state without touching expired ORM attributes after rollback."""
    await session.execute(
        update(Filings)
        .where(Filings.id == filing_id)
        .values(status="failed", error=error[:500], updated_at=utcnow_naive())
    )
    await session.commit()


async def requeue_stale_filings(
    session: AsyncSession,
    in_progress_status: str,
    reset_status: str,
    older_than_minutes: int | None = 30,
) -> int:
    """Reset filings left in an in-progress status past the timeout."""
    if older_than_minutes is None:
        return 0
    cutoff = utcnow_naive() - timedelta(minutes=older_than_minutes)
    stmt = (
        update(Filings)
        .where(
            Filings.status == in_progress_status,
            Filings.updated_at < cutoff,
        )
        .values(status=reset_status, updated_at=utcnow_naive())
    )
    result = await session.execute(stmt)
    await session.commit()
    return result.rowcount or 0
