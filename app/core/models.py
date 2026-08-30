import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _id() -> str:
    return uuid.uuid4().hex


class Base(DeclarativeBase):
    pass


class Proposal(Base):
    __tablename__ = "proposals"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    type: Mapped[str] = mapped_column(String)  # matches a workflows.yaml id
    title: Mapped[str] = mapped_column(String, default="")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)  # all form fields, no schema churn

    created_by: Mapped[str] = mapped_column(String)
    state: Mapped[str] = mapped_column(String, default="DRAFT")  # DRAFT|IN_REVIEW|APPROVED|REJECTED|GONE_QUIET
    current_desk: Mapped[str | None] = mapped_column(String, nullable=True)  # null when ball is with applicant

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    deadline_date: Mapped[str | None] = mapped_column(String, nullable=True)
    parent_id: Mapped[str | None] = mapped_column(String, ForeignKey("proposals.id"), nullable=True)


class Step(Base):
    __tablename__ = "steps"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    proposal_id: Mapped[str] = mapped_column(String, ForeignKey("proposals.id"))
    desk_id: Mapped[str] = mapped_column(String)
    order_index: Mapped[int] = mapped_column(default=0)

    status: Mapped[str] = mapped_column(String, default="PENDING")  # PENDING|APPROVED|REJECTED
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    why_selected: Mapped[str | None] = mapped_column(Text, nullable=True)  # "budget > 0" — shown in preview

    arrived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    acted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Event(Base):
    """Append-only. Powers all analytics. Never updated, never deleted."""

    __tablename__ = "events"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    proposal_id: Mapped[str] = mapped_column(String, ForeignKey("proposals.id"))
    actor: Mapped[str] = mapped_column(String, default="system")
    actor_type: Mapped[str] = mapped_column(String, default="SYSTEM")  # STUDENT|DESK|SYSTEM

    action: Mapped[str] = mapped_column(String)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    user_id: Mapped[str] = mapped_column(String)
    proposal_id: Mapped[str | None] = mapped_column(String, ForeignKey("proposals.id"), nullable=True)
    message: Mapped[str] = mapped_column(Text)
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Attachment(Base):
    """A document a student attached to a proposal. Files live on disk under
    uploads/<proposal_id>/ (see core/attachments.py); this row is just the
    metadata + download path."""

    __tablename__ = "attachments"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    proposal_id: Mapped[str] = mapped_column(String, ForeignKey("proposals.id"))
    filename: Mapped[str] = mapped_column(String)
    stored_path: Mapped[str] = mapped_column(String)  # relative to uploads/, also the /uploads URL suffix
    content_type: Mapped[str | None] = mapped_column(String, nullable=True)
    size_bytes: Mapped[int] = mapped_column(default=0)
    uploaded_by: Mapped[str] = mapped_column(String)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class CampusEvent(Base):
    """Venue conflict source."""

    __tablename__ = "campus_events"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    title: Mapped[str] = mapped_column(String)
    venue: Mapped[str] = mapped_column(String)
    start: Mapped[datetime] = mapped_column(DateTime)
    end: Mapped[datetime] = mapped_column(DateTime)
    created_by: Mapped[str] = mapped_column(String)
    proposal_id: Mapped[str | None] = mapped_column(String, ForeignKey("proposals.id"), nullable=True)
