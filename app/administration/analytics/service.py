"""⑤ Analysis, prediction, SPOF, gone-quiet. Every metric here is a query
over the append-only Event/Step tables — nothing needs recomputing when a
new metric is added.
"""
import statistics
from datetime import datetime

from sqlalchemy import func, select

from app.core.models import Event, Proposal, Step
from app.core.policy import policy


def where_is_it(p: Proposal) -> str:
    return p.current_desk or "WITH APPLICANT"


def median_dwell(db, desk_id: str) -> float | None:
    steps = db.execute(
        select(Step).where(
            Step.desk_id == desk_id,
            Step.arrived_at.is_not(None),
            Step.acted_at.is_not(None),
        )
    ).scalars().all()
    if not steps:
        return None
    durations = [(s.acted_at - s.arrived_at).total_seconds() / 86400 for s in steps]
    return statistics.median(durations)


def appearance_rate(db, desk_id: str) -> float:
    total = db.execute(select(func.count(func.distinct(Step.proposal_id)))).scalar() or 0
    if total == 0:
        return 0.0
    at_desk = db.execute(
        select(func.count(func.distinct(Step.proposal_id))).where(Step.desk_id == desk_id)
    ).scalar() or 0
    return at_desk / total


def predict(db, p: Proposal) -> float:
    remaining = db.execute(
        select(Step).where(Step.proposal_id == p.id, Step.status == "PENDING")
    ).scalars().all()
    total = 0.0
    for s in remaining:
        dwell = median_dwell(db, s.desk_id)
        total += dwell if dwell is not None else policy.desk(s.desk_id).sla_days
    return total


def spof(db) -> list[tuple[str, float, float | None]]:
    """appearance rate x median dwell, per desk."""
    return [(d.id, appearance_rate(db, d.id), median_dwell(db, d.id)) for d in policy.all_desks()]


def last_event_age(db, proposal: Proposal) -> float:
    """Days since the last Event on this proposal."""
    latest = db.execute(
        select(func.max(Event.timestamp)).where(Event.proposal_id == proposal.id)
    ).scalar()
    if latest is None:
        return 0.0
    return (datetime.utcnow() - latest).total_seconds() / 86400


def gone_quiet(db, days: int = 3) -> list[Proposal]:
    in_review = db.execute(select(Proposal).where(Proposal.state == "IN_REVIEW")).scalars().all()
    return [p for p in in_review if last_event_age(db, p) > days]
