"""Informal, student-initiated event creation. Same engine, different YAML.

Informal events are just students telling other students something is
happening — there's no approval chain (see policies/workflows.yaml, which
gives this workflow zero desks). Submitting one immediately schedules it,
so instead of the usual per-desk notifications, broadcast the details to
every student directly.
"""
from sqlalchemy import select

from app.core.models import Proposal
from app.student.notifications.service import notify
from app.student.proposals.service import generate_proposal


def create_informal_event(db, inputs: dict, created_by: str = "demo_student"):
    return generate_proposal(db, inputs, workflow_id="informal_event", created_by=created_by)


def _summary(proposal: Proposal) -> str:
    p = proposal.payload or {}
    parts = [proposal.title]
    if p.get("venue"):
        parts.append(f"at {p['venue']}")
    if p.get("event_date"):
        when = p["event_date"]
        if p.get("start_time"):
            when += f" {p['start_time']}"
            if p.get("end_time"):
                when += f"–{p['end_time']}"
        parts.append(f"on {when}")
    return " ".join(parts)


def broadcast_scheduled(db, proposal: Proposal) -> None:
    student_ids = {row[0] for row in db.execute(select(Proposal.created_by).distinct())}
    student_ids.add(proposal.created_by)
    message = f"New event scheduled: {_summary(proposal)}"
    for uid in student_ids:
        notify(db, uid, message, proposal_id=proposal.id)
