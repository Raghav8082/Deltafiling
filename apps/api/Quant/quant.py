from datetime import datetime, timezone
from sqlalchemy import select

from .compute import METRICS, gather_inputs

try:
    from models import Metrics
except ModuleNotFoundError:
    from apps.api.models import Metrics


async def compute_and_save(session, filing, facts):
    end = filing.report_date.isoformat()
    inputs = gather_inputs(facts, filing.accession_number, end)
    rows, skipped = [], []

    for name, m in METRICS.items():
        missing = [k for k in m["required"] if inputs.get(k) is None]
        if missing:
            skipped.append((name, f"missing {missing}"))
            continue

        values = {k: (inputs[k]["value"] if inputs.get(k) else None)
                  for k in m["required"] + m["optional"]}
        value = m["fn"](values)
        if value is None:
            skipped.append((name, "not computable (e.g. zero or negative denominator)"))
            continue

        used = {k: inputs[k] for k in m["required"] + m["optional"] if inputs.get(k)}
        rows.append({
            "filing_id": filing.id,
            "name": name,
            "period_end": filing.report_date,
            "value": value,
            "formula": m["formula"],
            "source_field": used,
            "computed_at": datetime.now(timezone.utc).replace(tzinfo=None),
        })

    if rows:
        result = await session.scalars(
            select(Metrics).where(
                Metrics.filing_id == filing.id,
                Metrics.period_end == filing.report_date,
            )
        )
        existing_by_name = {}
        for metric in result.all():
            existing_by_name.setdefault(metric.name, []).append(metric)

        for row in rows:
            existing = existing_by_name.get(row["name"])
            if existing:
                for metric in existing:
                    metric.value = row["value"]
                    metric.formula = row["formula"]
                    metric.source_field = row["source_field"]
                    metric.computed_at = row["computed_at"]
            else:
                session.add(Metrics(**row))

        await session.commit()
    return len(rows), skipped