from collections import Counter

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

try:
    from diffing.match import DEFAULT_THRESHOLD, check_invariants, match_paragraphs
    from diffing.noise import classify_noise
    from diffing.worddiff import assert_round_trip, word_diff
    from models.filings import Diff, Filings, Paragraphs, Section
except ModuleNotFoundError:
    from apps.api.diffing.match import DEFAULT_THRESHOLD, check_invariants, match_paragraphs
    from apps.api.diffing.noise import classify_noise
    from apps.api.diffing.worddiff import assert_round_trip, word_diff
    from apps.api.models.filings import Diff, Filings, Paragraphs, Section

DIFF_SECTIONS = ("Risk Factors", "MD&A")

# Per-section match thresholds (single config location).
SECTION_THRESHOLDS: dict[str, float] = {
    "Risk Factors": DEFAULT_THRESHOLD,
    "MD&A": DEFAULT_THRESHOLD,
}


async def find_prior_filing(
    session: AsyncSession,
    filing: Filings,
    section_name: str,
) -> Filings | None:
    """Return the latest prior filing of the same company/form with `section_name` parsed."""
    stmt = (
        select(Filings)
        .where(
            Filings.company_id == filing.company_id,
            Filings.form_type == filing.form_type,
            Filings.report_date < filing.report_date,
            select(Section.id)
            .where(Section.filing_id == Filings.id, Section.name == section_name)
            .exists(),
        )
        .order_by(Filings.report_date.desc())
        .limit(1)
    )
    return (await session.scalars(stmt)).first()


async def load_section(
    session: AsyncSession,
    filing_id,
    section_name: str,
) -> tuple[list, list[str]]:
    """Return ordered paragraph IDs and texts for a filing's section."""
    rows = (
        await session.execute(
            select(Paragraphs.id, Paragraphs.text)
            .join(Section, Section.id == Paragraphs.section_id)
            .where(Section.filing_id == filing_id, Section.name == section_name)
            .order_by(Paragraphs.position)
        )
    ).all()
    return [row[0] for row in rows], [row[1] for row in rows]


async def diff_filing(
    session: AsyncSession,
    filing: Filings,
    section_name: str,
    *,
    threshold: float | None = None,
) -> Counter | None:
    """Diff `filing` against its prior filing for `section_name` and store atomically."""
    new_ids, new_texts = await load_section(session, filing.id, section_name)
    if not new_texts:
        return None

    prior = await find_prior_filing(session, filing, section_name)
    if prior is None:
        return None

    old_ids, old_texts = await load_section(session, prior.id, section_name)
    if not old_texts:
        return None

    effective_threshold = (
        SECTION_THRESHOLDS.get(section_name, DEFAULT_THRESHOLD)
        if threshold is None
        else threshold
    )

    matches = match_paragraphs(old_texts, new_texts, threshold=effective_threshold)
    check_invariants(matches, len(old_texts), len(new_texts))

    diff_rows: list[Diff] = []
    for match in matches:
        change_type = match["change_type"]
        old_idx = match["old_idx"]
        new_idx = match["new_idx"]
        old_pid = old_ids[old_idx] if old_idx is not None else None
        new_pid = new_ids[new_idx] if new_idx is not None else None

        filtered_reason = None
        stored_word_diff = None
        if change_type == "modified":
            old_text = old_texts[old_idx]
            new_text = new_texts[new_idx]
            wd = word_diff(old_text, new_text)
            assert_round_trip(old_text, new_text, wd)
            filtered_reason = classify_noise(old_text, new_text, wd)
            stored_word_diff = {
                "ops": wd["ops"],
                "words_added": wd["words_added"],
                "words_removed": wd["words_removed"],
            }

        diff_rows.append(
            Diff(
                filing_id=filing.id,
                prev_filing_id=prior.id,
                old_paragraph_id=old_pid,
                new_paragraph_id=new_pid,
                section_name=section_name,
                change_type=change_type,
                similarity=match["similarity"],
                filtered_reason=filtered_reason,
                word_diff=stored_word_diff,
            )
        )

    await session.execute(
        delete(Diff).where(Diff.filing_id == filing.id, Diff.section_name == section_name)
    )
    session.add_all(diff_rows)
    await session.commit()

    return Counter(m["change_type"] for m in matches)
