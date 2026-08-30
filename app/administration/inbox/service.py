"""Desk approve / reject queue. Notifying the student on approve/reject
lives here rather than in state_machine.py — core/ imports nothing from
student/, so the cross-domain trigger belongs at this layer instead.
"""
from datetime import datetime

from sqlalchemy import select

from app.core import state_machine
from app.core.audit import audit
from app.core.models import Proposal, Step
from app.core.policy import policy
from app.student.notifications.service import notify


def queue(db, desk_id: str) -> list[Proposal]:
    return db.execute(select(Proposal).where(Proposal.current_desk == desk_id)).scalars().all()


def approve(db, proposal_id: str, desk_id: str, comment: str | None = None) -> Proposal:
    proposal = db.get(Proposal, proposal_id)
    proposal = state_machine.approve(db, proposal, desk=desk_id, comment=comment)
    desk_title = policy.desk(desk_id).title
    suffix = f": {comment}" if comment else ""
    if proposal.state == "APPROVED":
        notify(db, proposal.created_by, f"Your '{proposal.title}' was approved by all desks.{suffix}", proposal_id=proposal.id)
    else:
        notify(db, proposal.created_by, f"{desk_title} approved '{proposal.title}'{suffix}.", proposal_id=proposal.id)
    return proposal


def reject(db, proposal_id: str, desk_id: str, reason: str) -> Proposal:
    proposal = db.get(Proposal, proposal_id)
    proposal = state_machine.reject(db, proposal, desk=desk_id, reason=reason)
    desk_title = policy.desk(desk_id).title
    notify(db, proposal.created_by, f"{desk_title} rejected '{proposal.title}': {reason}", proposal_id=proposal.id)
    return proposal


def reply(db, proposal_id: str, desk_id: str, message: str) -> Proposal:
    """A real, mail-length response to the student — distinct from
    Approve/Reject. For a general_query proposal this IS the resolution
    (there's nothing else downstream to review), so it closes the single
    step out via the normal state machine. For every other proposal type
    it's a pure message: logged and delivered, no state change, so a desk
    can ask a clarifying question without forcing an approve/reject yet.
    """
    proposal = db.get(Proposal, proposal_id)
    desk_title = policy.desk(desk_id).title
    if proposal.type == "general_query":
        proposal = state_machine.approve(db, proposal, desk=desk_id, comment=message)
        notify(db, proposal.created_by, f"{desk_title} answered your question on '{proposal.title}': {message}", proposal_id=proposal.id)
        return proposal
    audit(db, proposal, actor=desk_id, actor_type="DESK", action="REPLIED", detail=message)
    notify(db, proposal.created_by, f"{desk_title} replied on '{proposal.title}': {message}", proposal_id=proposal.id)
    db.commit()
    return proposal


def forward(db, proposal_id: str, from_desk_id: str, to_desk_id: str, note: str | None = None) -> Proposal:
    """Hand a proposal to a different desk entirely — not one of the desks
    already in its routing chain, just whoever's actually the right person
    for this (a query that landed in the wrong place, a matter only one
    specific office can speak to). Reassigns the current pending step in
    place, so once the new desk approves/rejects/replies, the existing
    notify() calls already send it to proposal.created_by — the original
    student — same as any other action. No separate relay mechanism
    needed: the loop closes itself.
    """
    proposal = db.get(Proposal, proposal_id)
    if proposal.current_desk != from_desk_id:
        raise ValueError(f"Not {from_desk_id}'s turn — proposal is currently with {proposal.current_desk}")
    if to_desk_id == from_desk_id:
        raise ValueError("Already with that desk")
    to_title = policy.desk(to_desk_id).title  # raises if to_desk_id is unknown
    from_title = policy.desk(from_desk_id).title

    step = db.execute(
        select(Step).where(
            Step.proposal_id == proposal_id, Step.desk_id == from_desk_id, Step.status == "PENDING"
        )
    ).scalars().first()
    if not step:
        raise ValueError(f"No pending step for {from_desk_id} on this proposal")
    step.desk_id = to_desk_id
    step.arrived_at = datetime.utcnow()
    proposal.current_desk = to_desk_id

    detail = f"{from_title} -> {to_title}" + (f": {note}" if note else "")
    audit(db, proposal, actor=from_desk_id, actor_type="DESK", action="FORWARDED", detail=detail)
    suffix = f": {note}" if note else ""
    notify(db, proposal.created_by, f"{from_title} forwarded '{proposal.title}' to {to_title}{suffix}", proposal_id=proposal.id)
    db.commit()
    return proposal
