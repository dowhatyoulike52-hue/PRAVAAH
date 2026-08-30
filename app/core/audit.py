"""Writes Event rows. Called from state_machine.py and the generation/routing
services — never called ad hoc from routes, so the log stays a structural
guarantee rather than a convention people remember to follow.
"""
from app.core.models import Event, Proposal


def audit(
    db,
    proposal: Proposal,
    action: str,
    actor: str = "system",
    actor_type: str = "SYSTEM",
    detail: str | None = None,
) -> Event:
    event = Event(
        proposal_id=proposal.id,
        actor=actor,
        actor_type=actor_type,
        action=action,
        detail=detail,
    )
    db.add(event)
    db.flush()
    return event
