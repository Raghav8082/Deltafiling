from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

try:
    from config.database import AsyncSessionLocal, get_db
    from models.company import Company
    from models.filings import Filings, Paragraphs, Section
    from pipeline import run_pipeline
except ModuleNotFoundError:
    from apps.api.config.database import AsyncSessionLocal, get_db
    from apps.api.models.company import Company
    from apps.api.models.filings import Filings, Paragraphs, Section
    from apps.api.pipeline import run_pipeline

app = FastAPI(title="Delta filing Backend is Running")


def get_session_factory():
    return AsyncSessionLocal


class PipelineRunRequest(BaseModel):
    tickers: list[str] | None = None
    include_older: bool = False
    n_10k: int | None = 3
    n_10q: int | None = 4
    fetch_limit: int | None = None
    parse_limit: int | None = None
    retry_failed: bool = False
    stale_minutes: int | None = 30
    skip_detect: bool = False
    skip_fetch: bool = False
    skip_parse: bool = False


@app.get("/")
def root():
    return {"message": "DeltaFiling API is now running"}


@app.get("/pipeline/status")
async def pipeline_status(db: AsyncSession = Depends(get_db)):
    status_rows = (
        await db.execute(
            select(Filings.status, func.count(Filings.id)).group_by(Filings.status)
        )
    ).all()
    by_status = {status: count for status, count in status_rows}
    section_count = await db.scalar(select(func.count()).select_from(Section)) or 0
    paragraph_count = await db.scalar(select(func.count()).select_from(Paragraphs)) or 0
    return {
        "by_status": by_status,
        "total_filings": sum(by_status.values()),
        "total_sections": section_count,
        "total_paragraphs": paragraph_count,
    }


@app.post("/pipeline/run")
async def trigger_pipeline(
    payload: PipelineRunRequest,
    session_factory=Depends(get_session_factory),
):
    return await run_pipeline(
        tickers=payload.tickers,
        include_older=payload.include_older,
        n_10k=payload.n_10k,
        n_10q=payload.n_10q,
        fetch_limit=payload.fetch_limit,
        parse_limit=payload.parse_limit,
        retry_failed=payload.retry_failed,
        stale_minutes=payload.stale_minutes,
        skip_detect=payload.skip_detect,
        skip_fetch=payload.skip_fetch,
        skip_parse=payload.skip_parse,
        session_factory=session_factory,
    )


@app.get("/filings")
async def list_filings(
    ticker: str | None = None,
    status: str | None = None,
    form_type: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(Filings, Company.ticker, Company.company_name)
        .join(Company, Company.id == Filings.company_id)
        .order_by(Filings.filing_date.desc())
        .limit(limit)
    )
    if ticker:
        stmt = stmt.where(Company.ticker == ticker.strip().upper())
    if status:
        stmt = stmt.where(Filings.status == status)
    if form_type:
        stmt = stmt.where(Filings.form_type == form_type)

    rows = (await db.execute(stmt)).all()
    return [
        {
            "id": str(filing.id),
            "ticker": comp_ticker,
            "company_name": company_name,
            "accession_number": filing.accession_number,
            "form_type": filing.form_type,
            "filing_date": filing.filing_date.isoformat(),
            "report_date": filing.report_date.isoformat(),
            "status": filing.status,
            "raw_html_path": filing.raw_html_path,
            "xbrl_path": filing.xbrl_path,
            "error": filing.error,
        }
        for filing, comp_ticker, company_name in rows
    ]


@app.get("/filings/{filing_id}/sections")
async def get_filing_sections(
    filing_id: UUID,
    include_paragraphs: bool = False,
    db: AsyncSession = Depends(get_db),
):
    filing = await db.get(Filings, filing_id)
    if filing is None:
        raise HTTPException(status_code=404, detail="Filing not found")

    stmt = (
        select(Section)
        .where(Section.filing_id == filing_id)
        .options(selectinload(Section.paragraphs))
    )
    sections = (await db.scalars(stmt)).all()

    serialized_sections = []
    for section in sections:
        ordered = sorted(section.paragraphs, key=lambda p: p.position)
        item = {
            "id": str(section.id),
            "name": section.name,
            "paragraph_count": len(ordered),
        }
        if include_paragraphs:
            item["paragraphs"] = [
                {
                    "position": p.position,
                    "text": p.text,
                    "text_hash": p.text_hash,
                }
                for p in ordered
            ]
        serialized_sections.append(item)

    return {
        "filing_id": str(filing.id),
        "accession_number": filing.accession_number,
        "form_type": filing.form_type,
        "status": filing.status,
        "sections": serialized_sections,
    }
