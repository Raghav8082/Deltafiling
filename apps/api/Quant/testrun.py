import asyncio
from pathlib import Path

from sqlalchemy import select

from .extraction import load_facts
from .quant import compute_and_save

try:
    from config.database import AsyncSessionLocal
    from models import Filings
except ModuleNotFoundError:
    from apps.api.config.database import AsyncSessionLocal
    from apps.api.models import Filings


async def main():
    async with AsyncSessionLocal() as session:
        result = await session.scalars(
            select(Filings).where(
                Filings.form_type == "10-K",
                Filings.status.in_(("fetched", "parsed")),
            )
        )
        filings = result.all()

        for filing in filings:
            if not filing.xbrl_path:
                print(f"{filing.accession_number}: skipped (no XBRL facts path)")
                continue

            facts_path = Path(filing.xbrl_path)
            if not facts_path.is_absolute():
                facts_path = Path(__file__).resolve().parents[1] / facts_path
            if not facts_path.is_file():
                print(f"{filing.accession_number}: skipped (facts file not found: {facts_path})")
                continue

            facts = load_facts(facts_path)
            saved, skipped = await compute_and_save(session, filing, facts)
            print(filing.accession_number, f"{saved} saved")
            for name, reason in skipped:
                print("   skipped", name, "-", reason)


if __name__ == "__main__":
    asyncio.run(main())