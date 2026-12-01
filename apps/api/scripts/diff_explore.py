import argparse
import asyncio
import sys
import time
from collections import Counter
from difflib import SequenceMatcher

from rapidfuzz import fuzz, process
from sqlalchemy import select

try:
    from config.database import AsyncSessionLocal, engine
    from diffing.similarity import normalize, text_hash
    from models import Company, Filings, Paragraphs, Section
except ModuleNotFoundError:
    from apps.api.config.database import AsyncSessionLocal, engine
    from apps.api.diffing.similarity import normalize, text_hash
    from apps.api.models import Company, Filings, Paragraphs, Section

engine.echo = False


async def load_paragraphs(session, filing_id, section_name: str):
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
    return [(p.position, p.text) for p in rows]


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
                    )
                    .order_by(Filings.report_date.desc())
                    .limit(2)
                )
            ).all()
            if len(filings) < 2:
                sys.exit("Need two parsed filings of this type for the ticker")
            new_f, old_f = filings
            new = await load_paragraphs(s, new_f.id, section_name)
            old = await load_paragraphs(s, old_f.id, section_name)
    finally:
        await engine.dispose()

    print(
        f"{ticker.upper()} {form}: new {new_f.report_date} ({len(new)} paragraphs) "
        f"vs old {old_f.report_date} ({len(old)} paragraphs)\n"
    )
    if not new or not old:
        print(f"No paragraphs found matching section '{section_name}'.")
        return

    # --- 1. exact matches by hash ---
    old_hashes = Counter(text_hash(t) for _, t in old)
    exact = [(i, t) for i, t in new if old_hashes.get(text_hash(t))]
    rest = [(i, t) for i, t in new if not old_hashes.get(text_hash(t))]
    print(f"exact matches: {len(exact)} of {len(new)}  |  left to compare: {len(rest)}\n")

    # --- 2. best score for each leftover new paragraph ---
    old_norm = [normalize(t) for _, t in old]
    scored = []
    for i, t in rest:
        m = process.extractOne(normalize(t), old_norm, scorer=fuzz.ratio)
        if m:
            _, score, idx = m
            scored.append((score / 100, i, t, old[idx][0], old[idx][1]))

    # --- 3. score distribution ---
    buckets = [
        (0.97, 1.01),
        (0.90, 0.97),
        (0.80, 0.90),
        (0.70, 0.80),
        (0.60, 0.70),
        (0.40, 0.60),
        (0.0, 0.40),
    ]
    print("best-match score distribution for non-identical new paragraphs:")
    for lo, hi in buckets:
        n = sum(1 for sc, *_ in scored if lo <= sc < hi)
        print(f"  {lo:.2f} - {min(hi, 1.0):.2f}: {n}")

    # --- 4. read real examples from each bucket ---
    print("\n=== EXAMPLES (read these, they matter more than the numbers) ===")
    for lo, hi in buckets:
        group = [x for x in scored if lo <= x[0] < hi][:3]
        if not group:
            continue
        print(f"\n##### score {lo:.2f} - {min(hi, 1.0):.2f} #####")
        for sc, ni, nt, oi, ot in group:
            print(f"\n[score {sc:.3f}]  new #{ni}  vs  old #{oi}")
            print("  OLD:", ot[:350])
            print("  NEW:", nt[:350])

    # --- 5. speed: difflib vs rapidfuzz on the same sample ---
    sample = [(normalize(t), old_norm[:40]) for _, t in rest[:20]]
    t0 = time.perf_counter()
    for a, olds in sample:
        for b in olds:
            SequenceMatcher(None, a, b).ratio()
    t1 = time.perf_counter()
    for a, olds in sample:
        for b in olds:
            fuzz.ratio(a, b)
    t2 = time.perf_counter()
    print(f"\nspeed on {len(sample)*40} pairs: difflib {t1-t0:.2f}s, rapidfuzz {t2-t1:.2f}s")


def main():
    parser = argparse.ArgumentParser(
        description="Explore paragraph similarity between the two newest parsed filings."
    )
    parser.add_argument("ticker", nargs="?", default="AAPL", help="Ticker symbol (default: AAPL)")
    parser.add_argument("form", nargs="?", default="10-K", help="Form type, e.g. 10-K or 10-Q (default: 10-K)")
    parser.add_argument("section", nargs="?", default="Risk Factors", help="Section name filter (default: Risk Factors)")
    parser.add_argument("--form", dest="form_opt", choices=["10-K", "10-Q"], help="Override form type")
    parser.add_argument("--section", dest="section_opt", help="Override section name filter")
    args = parser.parse_args()

    form = args.form_opt or args.form
    section_name = args.section_opt or args.section
    asyncio.run(run(args.ticker, form, section_name))


if __name__ == "__main__":
    main()
