"""Proposal history — the full timeline for one proposal."""
from sqlalchemy import select

from app.core.models import Event, Step


def history(db, proposal_id: str) -> list[Event]:
    return db.execute(
        select(Event).where(Event.proposal_id == proposal_id).order_by(Event.timestamp)
    ).scalars().all()


def steps(db, proposal_id: str) -> list[Step]:
    return db.execute(
        select(Step).where(Step.proposal_id == proposal_id).order_by(Step.order_index)
    ).scalars().all()
