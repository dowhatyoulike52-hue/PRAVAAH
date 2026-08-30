"""② Trigger-driven follow-ups. Never wait on a real timer in front of
judges — the UI exposes this as a "Simulate: event date passed" button
via force=True.
"""
import re
from datetime import date, timedelta

from sqlalchemy import select

from app.core.audit import audit
from app.core.models import Proposal
from app.core.policy import policy
from app.student.notifications.service import notify


def approved_with_followups(db) -> list[Proposal]:
    approved = db.execute(select(Proposal).where(Proposal.state == "APPROVED")).scalars().all()
    result = []
    for p in approved:
        wf = policy.workflow(p.type)
        if not wf.follow_up:
            continue
        already_has_child = db.execute(
            select(Proposal).where(Proposal.parent_id == p.id)
        ).scalars().first()
        if already_has_child:
            continue
        result.append(p)
    return result


def _followup_due(p: Proposal, follow_up: dict) -> bool:
    if not p.deadline_date:
        return False
    match = re.search(r"\+\s*(\d+)\s*day", follow_up.get("trigger", ""))
    days = int(match.group(1)) if match else 0
    try:
        due_date = date.fromisoformat(p.deadline_date) + timedelta(days=days)
    except ValueError:
        return False
    return date.today() >= due_date


def prefill_from(parent: Proposal) -> dict:
    payload = dict(parent.payload or {})
    payload["title"] = f"Post-Event Report: {parent.payload.get('title', parent.title)}"
    return payload


def fire_followups(db, force: bool = False) -> Proposal | None:
    child = None
    for p in approved_with_followups(db):
        wf = policy.workflow(p.type)
        if not force and not _followup_due(p, wf.follow_up):
            continue
        child = Proposal(
            type=wf.follow_up["workflow"],
            title=f"Post-Event Report: {p.title}",
            payload=prefill_from(p),
            created_by=p.created_by,
            state="DRAFT",
            parent_id=p.id,
        )
        db.add(child)
        db.flush()
        audit(db, child, action="FOLLOWUP_GENERATED", detail=f"from {p.id}")
        notify(db, p.created_by, "Your post-event report is ready — review and submit", proposal_id=child.id)
    db.commit()
    return child
