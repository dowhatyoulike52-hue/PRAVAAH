"""Pydantic — the contract between layers.

One ProposalPayload does three jobs: validates the HTTP request, is the
schema the LLM must conform to via structured output, and is what the
verifier checks against. Generation and validation cannot drift apart
because they're the same object.
"""
from typing import Literal

from pydantic import BaseModel, Field


class BudgetItem(BaseModel):
    label: str
    amount: float


class ProposalPayload(BaseModel):
    title: str
    description: str = ""

    budget_total: float = 0
    budget_items: list[BudgetItem] = Field(default_factory=list)
    sponsor_name: str | None = None
    sponsor_amount: float = 0

    venue: str | None = None
    venue_required: bool = False
    event_date: str | None = None  # ISO date
    start_time: str | None = None  # "HH:MM"
    end_time: str | None = None  # "HH:MM"

    external_guests: bool = False
    attendance: int = 0

    faculty_coordinator: str | None = None
    faculty_department: str | None = None

    # workflow-specific catch-all (leave days, complaint severity, room, etc.)
    extra: dict = Field(default_factory=dict)


class Tags(BaseModel):
    """The LLM classifier's ONLY output. Tags, never decisions."""

    topic: str = ""
    budget: float = 0
    venue_required: bool = False
    external_guests: bool = False
    end_time: str | None = None
    attendance: int = 0
    confidence: float = 1.0


class Issue(BaseModel):
    desk: str
    message: str
    blocking: bool = True


class WorkflowGuess(BaseModel):
    """Which official workflow a free-text 'general' request belongs to.
    Informal events never reach this — they're a separate category the
    student picks explicitly."""

    workflow_id: Literal[
        "event_permission", "leave_application", "club_activity",
        "hostel_complaint", "general_query", "academic_matter",
        "incident_report",
    ] = "event_permission"


class DeskGuess(BaseModel):
    """Which single desk should answer a general_query proposal — no chain,
    no logistics checklist, just the closest-matching functional desk."""

    desk_id: str
    reasoning: str = ""


class RevisionNeeds(BaseModel):
    """What a student still needs to provide, derived from a desk's
    rejection reason or follow-up message — read against the proposal
    that's already been drafted, not the raw feedback text alone."""

    needed: list[str] = Field(default_factory=list)
