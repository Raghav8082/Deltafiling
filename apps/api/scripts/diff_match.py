import asyncio
import sys
from collections import Counter

from sqlalchemy import select

try:
    from config.database import AsyncSessionLocal, engine
    from diffing.match import check_invariants, match_paragraphs
    from models import Company, Filings, Paragraphs, Section
except ModuleNotFoundError:
    from apps.api.config.database import AsyncSessionLocal, engine
    from apps.api.diffing.match import check_invariants, match_paragraphs
    from apps.api.models import Company, Filings, Paragraphs, Section

engine.echo = False


async def load(session, filing_id, section_name: str):
    rows = (
        await session.scalars(
            select(Paragraphs)
            .join(Section, Section.id == Paragraphs.section_id)
            .where(
                Section.filing_id == filing_id,
                Section.name.ilike(f"%{section_name}%"),
            )
            .order_by(Paragraphs.position)
        )
    ).all()
    return [p.text for p in rows]


async def run(ticker: str, form: str, section_name: str):
    try:
        async with AsyncSessionLocal() as s:
            filings = (
                await s.scalars(
                    select(Filings)
                    .join(Company, Company.id == Filings.company_id)
                    .where(
                        Company.ticker == ticker.upper(),
                        Filings.form_type == form,
                        Filings.status == "parsed",
                        select(Section.id)
                        .where(
                            Section.filing_id == Filings.id,
                            Section.name.ilike(f"%{section_name}%"),
                        )
                        .exists(),
                    )
                    .order_by(Filings.report_date.desc())
                    .limit(2)
                )
            ).all()
            if len(filings) < 2:
                sys.exit("Need two parsed filings")
            new_f, old_f = filings
            new = await load(s, new_f.id, section_name)
            old = await load(s, old_f.id, section_name)
    finally:
        await engine.dispose()

    print(
        f"{ticker.upper()} {form} {section_name}: "
        f"{new_f.report_date} ({len(new)}) vs {old_f.report_date} ({len(old)})\n"
    )

    # how sensitive is the result to the threshold?
    for th in (0.50, 0.60, 0.70, 0.80):
        r = match_paragraphs(old, new, th)
        check_invariants(r, len(old), len(new))
        c = Counter(x["change_type"] for x in r)
        print(
            f"threshold {th:.2f}: unchanged {c['unchanged']}, modified {c['modified']}, "
            f"added {c['added']}, removed {c['removed']}"
        )

    results = match_paragraphs(old, new)
    print("\n=== ADDED (read every one) ===")
    for r in results:
        if r["change_type"] == "added":
            print(f"\n+ new #{r['new_idx']}: {new[r['new_idx']][:300]}")
    print("\n=== REMOVED (read every one) ===")
    for r in results:
        if r["change_type"] == "removed":
            print(f"\n- old #{r['old_idx']}: {old[r['old_idx']][:300]}")
    print("\n=== MODIFIED, lowest scores first ===")
    mods = sorted(
        (r for r in results if r["change_type"] == "modified"),
        key=lambda r: r["similarity"],
    )
    for r in mods[:8]:
        print(f"\n[{r['similarity']}] new #{r['new_idx']} <- old #{r['old_idx']}")
        print("  OLD:", old[r["old_idx"]][:250])
        print("  NEW:", new[r["new_idx"]][:250])


def main():
    ticker = sys.argv[1] if len(sys.argv) > 1 else "AAPL"
    form = sys.argv[2] if len(sys.argv) > 2 else "10-K"
    section_name = sys.argv[3] if len(sys.argv) > 3 else "Risk Factors"
    asyncio.run(run(ticker, form, section_name))


if __name__ == "__main__":
    main()
