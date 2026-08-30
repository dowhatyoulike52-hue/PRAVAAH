"""② Notifications inbox + polling."""
from sqlalchemy import func, select

from app.core.models import Notification


def notify(db, user_id: str, message: str, proposal_id: str | None = None) -> Notification:
    n = Notification(user_id=user_id, proposal_id=proposal_id, message=message)
    db.add(n)
    db.flush()
    db.commit()
    return n


def unread_count(db, user_id: str) -> int:
    return db.execute(
        select(func.count()).select_from(Notification).where(
            Notification.user_id == user_id, Notification.read.is_(False)
        )
    ).scalar()


def inbox(db, user_id: str, unread_only: bool = False) -> list[Notification]:
    stmt = select(Notification).where(Notification.user_id == user_id).order_by(
        Notification.created_at.desc()
    )
    if unread_only:
        stmt = stmt.where(Notification.read.is_(False))
    return db.execute(stmt).scalars().all()


def mark_read(db, notification_id: str) -> Notification | None:
    n = db.get(Notification, notification_id)
    if n:
        n.read = True
        db.commit()
    return n
