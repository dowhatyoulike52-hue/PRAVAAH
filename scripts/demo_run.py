"""Walks the full demo path in pure Python, no browser involved. When this
prints all twelve steps correctly, the project is functionally done —
everything after that is presentation.

Run from the project root: python scripts/demo_run.py
Runs with a mock LLM brain by default (see app/core/llm.py) — set
ANTHROPIC_API_KEY to use the real model instead, no code changes needed.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8")

from app.administration.analytics.service import predict, spof
from app.administration.inbox.service import approve, reject
from app.administration.routing.service import route
from app.administration.scheduler.jobs import fire_followups
from app.core import state_machine
from app.core.db import SessionLocal, create_all
from app.student.notifications.service import unread_count
from app.student.proposals.service import generate_proposal
from app.student.verification.service import verify


def main():
    create_all()
    db = SessionLocal()

    p = generate_proposal(
        db,
        inputs={
            "club": "Robotics Club",
            "activity": "Annual tech showcase with external speakers",
            "event_date": "2026-09-15",
            "start_time": "17:00",
            "end_time": "21:00",
            "venue": "Main Auditorium",  # already booked in seed.py that evening — flags 1 of the demo's 2 issues
            "expected_attendance": 300,
            "budget_total": 45000,
            "budget_items": [
                {"label": "Speaker travel", "amount": 20000},
                {"label": "Refreshments", "amount": 15000},
                {"label": "Banners and printing", "amount": 10000},
            ],
            # sponsor_name omitted on purpose: sponsor_amount without a sponsor
            # name flags the demo's 2nd issue, on a different desk (ar_accounts)
            "sponsor_amount": 15000,
            "faculty_coordinator": "Dr. Rao",
            "faculty_department": "Computer Science",
            "external_guests": True,
        },
        workflow_id="event_permission",
    )
    print(f"① Generated: {p.title}")

    steps = route(db, p)
    print(f"④ Routed to: {[s.desk_id for s in steps]}")
    for s in steps:
        print(f"    {s.desk_id} because {s.why_selected}")

    issues = verify(db, p, steps)
    print(f"③ Found {len(issues)} issues:")
    for i in issues:
        print(f"    [{i.desk}] {i.message}")

    state_machine.submit(db, p)
    approve(db, p.id, desk_id="faculty_advisor")
    approve(db, p.id, desk_id="ar_accounts")
    reject(db, p.id, desk_id="pic_clubs_events", reason="Venue booked that evening")
    print(f"② Notifications: {unread_count(db, p.created_by)}")

    state_machine.resubmit(db, p)
    state_machine.approve_all(db, p)
    print(f"⑤ Analytics: {spof(db)}, predicted: {predict(db, p)}")

    child = fire_followups(db, force=True)
    if child:
        print(f"② Follow-up generated, pre-filled: {child.payload.get('budget_total')}")
    else:
        print("② No follow-up generated (workflow has no follow_up config or already exists)")

    db.close()


if __name__ == "__main__":
    main()
