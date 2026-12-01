import asyncio
from pathlib import Path

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

try:
    from config.database import AsyncSessionLocal
    from models.filings import Filings, Paragraphs, Section
    from Parser.client import clean_filing
    from Parser.sections import split_sections, text_hash
    from pipeline_utils import (
        claim_next_filing,
        mark_filing_failed,
        requeue_stale_filings,
        utcnow_naive,
    )
except ModuleNotFoundError:
    from apps.api.config.database import AsyncSessionLocal
    from apps.api.models.filings import Filings, Paragraphs, Section
    from apps.api.Parser.client import clean_filing
    from apps.api.Parser.sections import split_sections, text_hash
    from apps.api.pipeline_utils import (
        claim_next_filing,
        mark_filing_failed,
        requeue_stale_filings,
        utcnow_naive,
    )


def resolve_stored_path(stored_path: str) -> Path:
    path = Path(stored_path)
    if not path.is_absolute():
        path = Path(__file__).resolve().parents[1] / path
    return path


async def parse_and_save(session: AsyncSession, filing: Filings) -> tuple[int, int]:
    if not filing.raw_html_path:
        raise ValueError("no HTML path")

    html_path = resolve_stored_path(filing.raw_html_path)
    if not html_path.is_file():
        raise ValueError(f"HTML file not found: {html_path}")

    lines = clean_filing(html_path.read_text(encoding="utf-8", errors="replace"))
    drafts = split_sections(lines)
    item_sections = [draft for draft in drafts if draft.name != "Preamble"]
    if not item_sections:
        raise ValueError("no item sections found")

    await session.execute(
        delete(Paragraphs).where(
            Paragraphs.section_id.in_(
                select(Section.id).where(Section.filing_id == filing.id)
            )
        )
    )
    await session.execute(delete(Section).where(Section.filing_id == filing.id))
    await session.flush()

    paragraph_count = 0
    for draft in drafts:
        section = Section(filing_id=filing.id, name=draft.name)
        session.add(section)
        await session.flush()
        for position, text in enumerate(draft.paragraphs):
            session.add(
                Paragraphs(
                    section_id=section.id,
                    position=position,
                    text=text,
                    text_hash=text_hash(text),
                )
            )
            paragraph_count += 1

    return len(drafts), paragraph_count


async def claim_filing(session: AsyncSession) -> Filings | None:
    """Pick one fetched filing and mark it parsing so no one else takes it."""
    return await claim_next_filing(session, "fetched", "parsing")


async def requeue_failed_parses(session: AsyncSession) -> int:
    """Reset failed filings that already have HTML fetched back to 'fetched'."""
    stmt = (
        update(Filings)
        .where(Filings.status == "failed", Filings.raw_html_path.is_not(None))
        .values(status="fetched", error=None, updated_at=utcnow_naive())
    )
    result = await session.execute(stmt)
    await session.commit()
    return result.rowcount or 0


async def process(session: AsyncSession, filing: Filings) -> tuple[int, int]:
    section_count, paragraph_count = await parse_and_save(session, filing)
    filing.status = "parsed"
    filing.error = None
    filing.updated_at = utcnow_naive()
    await session.commit()
    return section_count, paragraph_count


async def run(
    limit: int | None = None,
    *,
    stale_minutes: int | None = 30,
    retry_failed: bool = False,
    session_factory=AsyncSessionLocal,
) -> dict:
    parsed = 0
    failed = 0
    requeued = 0
    total_sections = 0
    total_paragraphs = 0
    errors: list[dict] = []

    async with session_factory() as session:
        requeued += await requeue_stale_filings(
            session, "parsing", "fetched", stale_minutes
        )
        if retry_failed:
            requeued += await requeue_failed_parses(session)

        while True:
            if limit is not None and parsed >= limit:
                print(f"Reached batch limit of {limit} filings.")
                break

            filing = await claim_filing(session)
            if filing is None:
                print("No more fetched filings.")
                break

            filing_id = filing.id
            accession = filing.accession_number
            form_type = filing.form_type

            try:
                section_count, paragraph_count = await process(session, filing)
                parsed += 1
                total_sections += section_count
                total_paragraphs += paragraph_count
                print(
                    f"Parsed {accession} ({form_type}): "
                    f"{section_count} sections, {paragraph_count} paragraphs"
                )
            except Exception as e:
                await session.rollback()
                await mark_filing_failed(session, filing_id, str(e))
                failed += 1
                errors.append({"accession_number": accession, "error": str(e)[:500]})
                print(f"FAILED {accession}: {e}")

    return {
        "parsed": parsed,
        "failed": failed,
        "requeued": requeued,
        "sections": total_sections,
        "paragraphs": total_paragraphs,
        "errors": errors,
    }


if __name__ == "__main__":
    asyncio.run(run())
