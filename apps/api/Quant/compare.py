from sqlalchemy import select

try:
    from models import Filings, MetricChange, Metrics
except ModuleNotFoundError:
    from apps.api.models import Filings, MetricChange, Metrics


THRESHOLDS = {
    "gross_margin": ("abs", 0.03),
    "operating_margin": ("abs", 0.03),
    "revenue_growth": ("abs", 0.10),
    "free_cash_flow": ("rel", 0.20),
    "debt_to_equity": ("rel", 0.25),
    "receivables_to_revenue": ("abs", 0.03),
}


async def find_prior_filing(session, filing):
    result = await session.scalars(
        select(Filings)
        .where(
            Filings.company_id == filing.company_id,
            Filings.form_type == filing.form_type,
            Filings.report_date < filing.report_date,
        )
        .order_by(Filings.report_date.desc())
        .limit(1)
    )
    return result.first()


async def metrics_by_name(session, filing_id):
    result = await session.scalars(
        select(Metrics).where(Metrics.filing_id == filing_id)
    )
    return {metric.name: float(metric.value) for metric in result.all()}


def compute_change(kind, value, prior):
    if kind == "abs":
        return value - prior, None
    if kind == "rel":
        if prior == 0:
            return None, "prior value is zero"
        return (value - prior) / abs(prior), None
    raise ValueError(f"Unsupported change type: {kind}")


def build_changes(filing_id, prior_filing_id, current, previous):
    rows = []
    for name, (kind, threshold) in THRESHOLDS.items():
        if name not in current or name not in previous:
            continue

        value, prior_value = current[name], previous[name]
        change, reason = compute_change(kind, value, prior_value)
        sign_flip = (
            name == "free_cash_flow"
            and (value < 0) != (prior_value < 0)
        )
        if change is None and not sign_flip:
            continue

        flagged = sign_flip or abs(change) >= threshold
        if sign_flip:
            flagged, reason = True, "sign flip"
        direction_change = change if change is not None else value - prior_value

        rows.append(
            {
                "filing_id": filing_id,
                "prev_filing_id": prior_filing_id,
                "name": name,
                "value": value,
                "prior_value": prior_value,
                "change": change,
                "change_type": kind,
                "threshold": threshold,
                "flagged": flagged,
                "direction": (
                    "up"
                    if direction_change > 0
                    else "down"
                    if direction_change < 0
                    else "flat"
                ),
                "reason": reason,
            }
        )
    return rows


async def compare_filing(session, filing):
    prior = await find_prior_filing(session, filing)
    if prior is None:
        return 0

    current = await metrics_by_name(session, filing.id)
    previous = await metrics_by_name(session, prior.id)
    rows = build_changes(filing.id, prior.id, current, previous)
    if not rows:
        return 0

    result = await session.scalars(
        select(MetricChange).where(MetricChange.filing_id == filing.id)
    )
    existing_by_name = {}
    for metric_change in result.all():
        existing_by_name.setdefault(metric_change.name, []).append(metric_change)

    for row in rows:
        existing = existing_by_name.get(row["name"])
        if existing:
            for metric_change in existing:
                for key, value in row.items():
                    setattr(metric_change, key, value)
        else:
            session.add(MetricChange(**row))

    await session.commit()
    return len(rows)
