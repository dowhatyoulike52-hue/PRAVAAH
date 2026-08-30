"""Seeds ~200 historical proposals so the analytics aren't empty. No LLM
calls — routing is computed with the same pure `evaluate()` rules against
synthetic tags, and dwell times/timestamps are randomised around each
desk's sla_days so median_dwell/spof/gone_quiet have something real to
chew on.

Run from the project root: python scripts/seed.py
"""
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.administration.routing.ordering import order
from app.administration.routing.selector import evaluate
from app.core.audit import audit
from app.core.db import SessionLocal, create_all
from app.core.models import CampusEvent, Notification, Proposal, Step
from app.core.policy import policy

random.seed(42)

STUDENTS = [f"student{i}@campus.edu" for i in range(1, 31)]
CLUBS = ["Robotics Club", "Drama Society", "Coding Club", "Debate Society", "Music Club", "Photography Club"]
VENUES = ["Main Auditorium", "Seminar Hall A", "Open Air Theatre", "Sports Complex", "Conference Room 2"]

WORKFLOW_WEIGHTS = {
    "event_permission": 0.35,
    "club_activity": 0.2,
    "leave_application": 0.2,
    "informal_event": 0.15,
    "hostel_complaint": 0.1,
}


def _synthetic_context(workflow_id: str) -> dict:
    budget = random.choice([0, 0, 2000, 5000, 15000, 40000])
    venue_required = random.random() < 0.6
    return {
        "topic": workflow_id,
        "budget": budget,
        "venue_required": venue_required,
        "external_guests": random.random() < 0.3,
        "end_time": random.choice(["18:00", "19:30", "21:00", "22:30"]),
        "attendance": random.choice([20, 60, 120, 300]),
        "days": random.choice([1, 2, 4, 7]),
        "severity": random.choice(["low", "high"]),
        "confidence": 1.0,
    }


def _payload_for(workflow_id: str, ctx: dict, event_date: datetime) -> dict:
    club = random.choice(CLUBS)
    base = {
        "title": f"{club} — {workflow_id.replace('_', ' ').title()}",
        "description": "Seeded historical record for analytics.",
        "budget_total": ctx["budget"],
        "budget_items": (
            [{"label": "Misc", "amount": ctx["budget"]}] if ctx["budget"] else []
        ),
        "venue": random.choice(VENUES) if ctx["venue_required"] else None,
        "venue_required": ctx["venue_required"],
        "event_date": event_date.date().isoformat(),
        "start_time": "17:00",
        "end_time": ctx["end_time"],
        "external_guests": ctx["external_guests"],
        "attendance": ctx["attendance"],
        "faculty_coordinator": "Dr. Rao",
        "faculty_department": "Computer Science",
        "extra": {"days": ctx["days"], "severity": ctx["severity"]},
    }
    return base


def _resolve_steps(db, proposal: Proposal, workflow, ctx: dict, created_at: datetime, outcome: str):
    """outcome: 'approved' | 'rejected' | 'in_review' | 'gone_quiet'"""
    chosen = [d for d in workflow.desks if evaluate(d.applies_when, ctx)]
    ordered = order(chosen)

    cursor = created_at
    reject_at = None
    if outcome == "rejected":
        reject_at = random.randint(0, max(len(ordered) - 1, 0))

    steps = []
    for i, d in enumerate(ordered):
        desk = policy.desk(d.desk)
        dwell_days = max(0.1, random.gauss(desk.sla_days, desk.sla_days * 0.4))
        arrived = cursor
        step = Step(proposal_id=proposal.id, desk_id=d.desk, order_index=d.order, why_selected=d.applies_when)

        if outcome == "approved" or (outcome == "rejected" and i < reject_at):
            acted = arrived + timedelta(days=dwell_days)
            step.status = "APPROVED"
            step.arrived_at = arrived
            step.acted_at = acted
            audit(db, proposal, actor=d.desk, actor_type="DESK", action="APPROVED", detail=d.desk)
            cursor = acted
        elif outcome == "rejected" and i == reject_at:
            acted = arrived + timedelta(days=dwell_days)
            step.status = "REJECTED"
            step.arrived_at = arrived
            step.acted_at = acted
            step.reason = "Does not meet desk requirements"
            audit(db, proposal, actor=d.desk, actor_type="DESK", action="REJECTED", detail=step.reason)
            cursor = acted
        elif outcome == "rejected":  # after the reject point: never reached
            pass
        elif outcome in ("in_review", "gone_quiet") and i == 0:
            step.status = "PENDING"
            step.arrived_at = arrived
            proposal.current_desk = d.desk
            audit(db, proposal, action="ARRIVED", detail=d.desk)
        else:
            step.status = "PENDING"

        steps.append(step)

    db.add_all(steps)

    if outcome == "approved":
        proposal.state = "APPROVED"
        proposal.current_desk = None
        audit(db, proposal, action="PROPOSAL_APPROVED")
    elif outcome == "rejected":
        proposal.state = "REJECTED"
        proposal.current_desk = None
    else:
        proposal.state = "IN_REVIEW"


def seed(n: int = 200):
    create_all()
    db = SessionLocal()

    now = datetime.utcnow()
    workflow_ids = list(WORKFLOW_WEIGHTS.keys())
    weights = list(WORKFLOW_WEIGHTS.values())
    gone_quiet_ids = []

    for i in range(n):
        workflow_id = random.choices(workflow_ids, weights=weights)[0]
        workflow = policy.workflow(workflow_id)
        ctx = _synthetic_context(workflow_id)

        days_ago = random.randint(1, 90)
        created_at = now - timedelta(days=days_ago)
        event_date = created_at + timedelta(days=random.randint(3, 20))

        if workflow_id == "informal_event":
            # No desks in this workflow -> always resolves instantly, same as the live app.
            outcome = "approved"
        else:
            r = random.random()
            if r < 0.70:
                outcome = "approved"
            elif r < 0.85:
                outcome = "rejected"
            elif r < 0.95:
                outcome = "in_review"
            else:
                outcome = "gone_quiet"

        proposal = Proposal(
            type=workflow_id,
            title=f"seed-{i}",
            payload=_payload_for(workflow_id, ctx, event_date),
            created_by=random.choice(STUDENTS),
            state="DRAFT",
            created_at=created_at,
            deadline_date=event_date.date().isoformat() if workflow.deadline_field else None,
        )
        proposal.title = proposal.payload["title"]
        db.add(proposal)
        db.flush()
        audit(db, proposal, actor=proposal.created_by, actor_type="STUDENT", action="GENERATED")
        audit(db, proposal, actor=proposal.created_by, actor_type="STUDENT", action="SUBMITTED")

        _resolve_steps(db, proposal, workflow, ctx, created_at, outcome)

        if outcome == "gone_quiet":
            gone_quiet_ids.append(proposal.id)

        if outcome in ("approved", "rejected") and random.random() < 0.3:
            db.add(
                Notification(
                    user_id=proposal.created_by,
                    proposal_id=proposal.id,
                    message=f"Your {workflow.label} was {outcome}.",
                    read=random.random() < 0.6,
                    created_at=created_at,
                )
            )

    db.commit()

    # A handful of campus events, including one that deliberately conflicts
    # with the live demo's venue/date so verification has a real issue to flag.
    db.add_all(
        [
            CampusEvent(
                title="Music Fest",
                venue="Main Auditorium",
                start=datetime(2026, 9, 15, 18, 0),
                end=datetime(2026, 9, 15, 22, 0),
                created_by="admin_seed",
            ),
            CampusEvent(
                title="Guest Lecture Series",
                venue="Seminar Hall A",
                start=now + timedelta(days=5, hours=10),
                end=now + timedelta(days=5, hours=12),
                created_by="admin_seed",
            ),
        ]
    )
    db.commit()

    # Backdate the *entire* event history for gone-quiet proposals so every
    # event (not just the latest) reads as stale — otherwise the still-recent
    # GENERATED/SUBMITTED events would become the new max on re-query.
    from app.core.models import Event

    for proposal_id in gone_quiet_ids:
        shift = timedelta(days=random.randint(4, 14))
        events = db.query(Event).filter(Event.proposal_id == proposal_id).all()
        for e in events:
            e.timestamp = e.timestamp - shift
    db.commit()

    total = db.query(Proposal).count()
    print(f"Seeded database: {total} proposals total.")
    db.close()


if __name__ == "__main__":
    seed()
