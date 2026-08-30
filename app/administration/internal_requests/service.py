"""Admin-to-admin proposals — one desk asking another desk to do or approve
something internal (leave application isn't the only paperwork; desks need
to talk to each other too). Uses the same Proposal/Step/state-machine
engine as every student workflow, but deliberately skips AI drafting and
routing: the requesting desk already knows exactly who they're asking, so
there's nothing to classify (see policies/workflows.yaml's internal_request,
which has an empty desk list for exactly this reason).
"""
from sqlalchemy import select

from app.core.audit import audit
from app.core.models import Proposal, Step
from app.core.policy import policy
from app.core.state_machine import submit
from app.student.notifications.service import notify


def create_internal_request(db, header: str, description: str, target_desk: str, created_by_desk: str) -> Proposal:
    title = header or "Internal Request"
    p = Proposal(
        type="internal_request",
        title=title,
        payload={"title": title, "description": description, "extra": {}},
        created_by=created_by_desk,
        state="DRAFT",
    )
    db.add(p)
    db.flush()
    audit(db, p, actor=created_by_desk, actor_type="DESK", action="GENERATED")

    db.add(Step(
        proposal_id=p.id, desk_id=target_desk, order_index=1,
        why_selected="picked directly by the requesting desk",
    ))
    audit(db, p, actor=created_by_desk, actor_type="DESK", action="ROUTED", detail=target_desk)
    db.commit()

    submit(db, p)
    notify(db, target_desk, f"{policy.desk(created_by_desk).title} sent a request: {title}", proposal_id=p.id)
    return p


def sent_by(db, desk_id: str) -> list[Proposal]:
    return list(
        db.execute(
            select(Proposal)
            .where(Proposal.type == "internal_request", Proposal.created_by == desk_id)
            .order_by(Proposal.created_at.desc())
        ).scalars()
    )
