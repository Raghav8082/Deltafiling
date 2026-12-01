import argparse
import asyncio
import re

from sqlalchemy import delete, func, select

try:
    from config.database import AsyncSessionLocal, engine
    from diffing.similarity import text_hash
    from models import Company, Filings, Paragraphs, Section
    from Parser.client import clean_filing
    from Parser.run import resolve_stored_path
    from pipeline_utils import utcnow_naive
except ModuleNotFoundError:
    from apps.api.config.database import AsyncSessionLocal, engine
    from apps.api.diffing.similarity import text_hash
    from apps.api.models import Company, Filings, Paragraphs, Section
    from apps.api.Parser.client import clean_filing
    from apps.api.Parser.run import resolve_stored_path
    from apps.api.pipeline_utils import utcnow_naive

engine.echo = False

# name -> (start heading, end heading, minimum characters for the section to count)
SECTIONS = {
    "10-K": {
        "Risk Factors": (r"^item\s*1a\b", r"^item\s*(1b|1c|2)\b", 3000),
        "MD&A":         (r"^item\s*7\b",  r"^item\s*(7a|8)\b",    3000),
    },
    "10-Q": {
        "Risk Factors": (r"^item\s*1a\b", r"^item\s*(2|3|4|5|6)\b", 100),
        "MD&A":         (r"^item\s*2\b",  r"^item\s*(3|4)\b",       1500),
    },
}
MAX_HEADING_LEN = 150
MIN_PARAGRAPH_LEN = 40


def find_section(lines, start_pat, end_pat, min_chars):
    """Return the body lines of the best-matching section, or None.

    The table of contents also contains 'Item 1A' and 'Item 1B' lines, but the
    span between them is tiny. So: try every start candidate, pair it with the
    next end heading, and keep the candidate with the longest body.
    """
    start_re = re.compile(start_pat, re.I)
    end_re = re.compile(end_pat, re.I)
    starts = [i for i, l in enumerate(lines)
              if len(l) <= MAX_HEADING_LEN and start_re.match(l)]
    ends = [i for i, l in enumerate(lines)
            if len(l) <= MAX_HEADING_LEN and end_re.match(l)]

    best, best_size = None, 0
    for s in starts:
        e = next((x for x in ends if x > s), None)
        if e is None:
            continue                      # no closing heading: don't guess
        body = lines[s + 1:e]
        size = sum(len(l) for l in body)
        if size > best_size:
            best, best_size = body, size
    return best if best_size >= min_chars else None


def to_paragraphs(body):
    out = []
    for line in body:
        if len(line) < MIN_PARAGRAPH_LEN:
            continue                      # page numbers, short sub-headings
        if sum(c.isalpha() for c in line) / len(line) < 0.6:
            continue                      # mostly numbers or symbols (table rows)
        # join a line that continues the previous sentence
        if out and not re.search(r'[.!?:;)"\u201d\u2019]$', out[-1]) and line[:1].islower():
            out[-1] += " " + line
        else:
            out.append(line)
    return out


def parse_html(path, form):
    html = resolve_stored_path(path).read_text(encoding="utf-8", errors="replace")
    lines = clean_filing(html)
    result = {}
    for name, (start, end, min_chars) in SECTIONS[form].items():
        body = find_section(lines, start, end, min_chars)
        paras = to_paragraphs(body) if body else []
        result[name] = paras or None
    return result


async def save(session, filing, result):
    old_sections = select(Section.id).where(Section.filing_id == filing.id)
    await session.execute(delete(Paragraphs).where(Paragraphs.section_id.in_(old_sections)))
    await session.execute(delete(Section).where(Section.filing_id == filing.id))
    for name, paras in result.items():
        if not paras:
            continue
        sec = Section(filing_id=filing.id, name=name)
        session.add(sec)
        await session.flush()
        session.add_all([
            Paragraphs(section_id=sec.id, position=i, text=t, text_hash=text_hash(t))
            for i, t in enumerate(paras)
        ])
    filing.status = "parsed"
    filing.error = None
    filing.updated_at = utcnow_naive()
    await session.commit()


async def run(args):
    try:
        async with AsyncSessionLocal() as session:
            q = (
                select(Filings)
                .join(Company, Company.id == Filings.company_id)
                .where(
                    Company.ticker == args.ticker.upper(),
                    Filings.raw_html_path.is_not(None),
                    Filings.form_type.in_(list(SECTIONS)),
                )
            )
            if args.form:
                q = q.where(Filings.form_type == args.form)
            if args.accession:
                q = q.where(Filings.accession_number == args.accession)
            filings = (await session.scalars(q.order_by(Filings.report_date.desc()))).all()

            if not filings:
                print("No fetched 10-K/10-Q filings found. Run backfill.py and ingest_worker.py first.")
                return

            for f in filings:
                label = f"{f.form_type} {f.report_date} {f.accession_number}"
                has = await session.scalar(
                    select(func.count()).select_from(Section).where(Section.filing_id == f.id)
                )
                if has and not args.force and not args.dry_run:
                    print(f"skip   {label} (already parsed, use --force)")
                    continue
                try:
                    result = parse_html(f.raw_html_path, f.form_type)
                except Exception as e:
                    print(f"FAILED {label}: {e}")
                    continue

                print(f"\n{label}")
                for name, paras in result.items():
                    if not paras:
                        print(f"   {name}: NOT FOUND")
                        continue
                    print(f"   {name}: {len(paras)} paragraphs")
                    print(f"      first: {paras[0][:110]}")
                    print(f"      last:  {paras[-1][:110]}")

                if args.dry_run:
                    continue
                if not any(result.values()):
                    print("   nothing found, not saving")
                    continue
                await save(session, f, result)
                print("   saved")
    finally:
        await engine.dispose()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ticker")
    ap.add_argument("--form", choices=["10-K", "10-Q"])
    ap.add_argument("--accession")
    ap.add_argument("--force", action="store_true", help="re-parse filings that already have sections")
    ap.add_argument("--dry-run", action="store_true", help="show results, write nothing")
    args = ap.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
