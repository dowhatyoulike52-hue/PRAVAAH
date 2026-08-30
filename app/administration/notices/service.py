"""Broadcast an announcement from a desk to every student — no approval
chain, no target proposal, same "every known student" derivation as
student/events/service.py's informal-event broadcast (there's no separate
User table, so distinct Proposal.created_by is the closest thing to a
student roster this system has).
"""
from sqlalchemy import select

from app.core.models import Proposal
from app.core.policy import policy
from app.student.notifications.service import notify


def post_notice(db, desk_id: str, message: str) -> int:
    desk_ids = {d.id for d in policy.all_desks()}
    student_ids = {row[0] for row in db.execute(select(Proposal.created_by).distinct())} - desk_ids
    desk_title = policy.desk(desk_id).title
    full_message = f"Notice from {desk_title}: {message}"
    for uid in student_ids:
        notify(db, uid, full_message)
    return len(student_ids)
