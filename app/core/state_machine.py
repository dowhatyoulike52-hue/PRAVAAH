"""THE ONLY place proposal state changes. Every transition writes an Event
row in the same function, so the audit log is a structural guarantee, not
a convention people remember to follow.
"""
from datetime import datetime

from sqlalchemy import select

from app.core.audit import audit
from app.core.models import Proposal, Step


def _steps(db, proposal: Proposal) -> list[Step]:
    return list(
        db.execute(
            select(Step).where(Step.proposal_id == proposal.id).order_by(Step.order_index)
        ).scalars()
    )


def _advance(db, proposal: Proposal):
    """Move current_desk to the next PENDING step, or close out the proposal
    if none remain."""
    pending = [s for s in _steps(db, proposal) if s.status == "PENDING"]
    if not pending:
        proposal.state = "APPROVED"
        proposal.current_desk = None
        audit(db, proposal, action="PROPOSAL_APPROVED")
        return
    next_step = min(pending, key=lambda s: s.order_index)
    next_step.arrived_at = datetime.utcnow()
    proposal.current_desk = next_step.desk_id
    audit(db, proposal, action="ARRIVED", detail=next_step.desk_id)


def submit(db, proposal: Proposal):
    if proposal.state not in ("DRAFT", "REJECTED"):
        raise ValueError(f"Cannot submit from state {proposal.state}")
    proposal.state = "IN_REVIEW"
    audit(db, proposal, actor=proposal.created_by, actor_type="STUDENT", action="SUBMITTED")
    _advance(db, proposal)
    db.commit()
    return proposal


def approve(db, proposal: Proposal, desk: str, comment: str | None = None):
    if proposal.current_desk != desk:
        raise ValueError(f"Not {desk}'s turn — proposal is currently with {proposal.current_desk}")
    step = next(s for s in _steps(db, proposal) if s.desk_id == desk and s.status == "PENDING")
    step.status = "APPROVED"
    step.reason = comment or None
    step.acted_at = datetime.utcnow()
    audit(db, proposal, actor=desk, actor_type="DESK", action="APPROVED", detail=comment or desk)
    _advance(db, proposal)
    db.commit()
    return proposal


def reject(db, proposal: Proposal, desk: str, reason: str):
    if proposal.current_desk != desk:
        raise ValueError(f"Not {desk}'s turn — proposal is currently with {proposal.current_desk}")
    step = next(s for s in _steps(db, proposal) if s.desk_id == desk and s.status == "PENDING")
    step.status = "REJECTED"
    step.reason = reason
    step.acted_at = datetime.utcnow()
    proposal.state = "REJECTED"
    proposal.current_desk = None  # ball back with the applicant
    audit(db, proposal, actor=desk, actor_type="DESK", action="REJECTED", detail=reason)
    db.commit()
    return proposal


def resubmit(db, proposal: Proposal):
    if proposal.state != "REJECTED":
        raise ValueError(f"Cannot resubmit from state {proposal.state}")
    for step in _steps(db, proposal):
        if step.status == "REJECTED":
            step.status = "PENDING"
            step.reason = None
            step.acted_at = None
    proposal.state = "IN_REVIEW"
    audit(db, proposal, actor=proposal.created_by, actor_type="STUDENT", action="RESUBMITTED")
    _advance(db, proposal)
    db.commit()
    return proposal


def approve_all(db, proposal: Proposal):
    """Convenience for demos/tests: approves every remaining PENDING step in order."""
    while True:
        pending = [s for s in _steps(db, proposal) if s.status == "PENDING"]
        if not pending:
            break
        approve(db, proposal, desk=min(pending, key=lambda s: s.order_index).desk_id)
    return proposal
