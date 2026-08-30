"""③ Pre-submission verification. Deterministic checks (arithmetic, dates,
venue conflicts) never touch the LLM — only the desk-specific checklist
items from policies/desks.yaml go through llm.check.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

from sqlalchemy import or_, select

from app.core import llm
from app.core.models import CampusEvent, Proposal, Step
from app.core.policy import policy
from app.core.schemas import Issue


def arithmetic_check(proposal: Proposal) -> list[Issue]:
    payload = proposal.payload or {}
    items = payload.get("budget_items") or []
    if not items:
        return []
    total = payload.get("budget_total") or 0
    summed = sum(item.get("amount", 0) for item in items)
    if round(summed, 2) != round(total, 2):
        return [
            Issue(
                desk="ar_accounts",
                message=f"Budget line items sum to {summed}, but budget_total is {total}",
                blocking=True,
            )
        ]
    return []


def date_check(proposal: Proposal) -> list[Issue]:
    payload = proposal.payload or {}
    event_date = payload.get("event_date")
    if not event_date:
        return []
    try:
        parsed = date.fromisoformat(event_date)
    except ValueError:
        return [Issue(desk="dean_student_welfare", message=f"event_date '{event_date}' is not a valid date", blocking=True)]
    if parsed < date.today():
        return [Issue(desk="dean_student_welfare", message=f"event_date {event_date} is in the past", blocking=True)]
    return []


def venue_conflict_check(db, proposal: Proposal) -> list[Issue]:
    payload = proposal.payload or {}
    if not payload.get("venue_required") or not payload.get("venue") or not payload.get("event_date"):
        return []
    venue = payload["venue"]
    try:
        day = date.fromisoformat(payload["event_date"])
    except ValueError:
        return []
    day_start = datetime.combine(day, datetime.min.time())
    day_end = datetime.combine(day, datetime.max.time())

    conflicts = db.execute(
        select(CampusEvent).where(
            CampusEvent.venue == venue,
            CampusEvent.start <= day_end,
            CampusEvent.end >= day_start,
            or_(CampusEvent.proposal_id.is_(None), CampusEvent.proposal_id != proposal.id),
        )
    ).scalars().all()

    return [
        Issue(
            desk="pic_clubs_events",
            message=f"Venue '{venue}' is already booked for '{c.title}' that day",
            blocking=True,
        )
        for c in conflicts
    ]


def informal_completeness_check(proposal: Proposal) -> list[Issue]:
    """Informal events skip every desk — there's no human downstream to
    catch a near-empty submission, so this is the only gate before it
    broadcasts to the entire student body."""
    if proposal.type != "informal_event":
        return []
    payload = proposal.payload or {}
    issues = []
    if not payload.get("event_date"):
        issues.append(Issue(
            desk="organizer",
            message="No date found — add one so people know when this is happening.",
            blocking=True,
        ))
    if len((payload.get("description") or "").split()) < 6:
        issues.append(Issue(
            desk="organizer",
            message="This needs more detail (what, where, when) — it broadcasts to every "
            "student immediately, with no review step to fix it afterward.",
            blocking=True,
        ))
    return issues


def query_completeness_check(proposal: Proposal) -> list[Issue]:
    """A question has nothing to verify against a desk's operational
    checklist (venue, budget, timing — none of that applies). The only
    thing worth gating on is whether the question is actually answerable."""
    if proposal.type != "general_query":
        return []
    text = (proposal.payload or {}).get("description") or ""
    if len(text.split()) < 4:
        return [Issue(
            desk="registrar",
            message="Add a little more detail so the desk can actually answer this.",
            blocking=True,
        )]
    return []


def _join_and(items: list[str]) -> str:
    if len(items) <= 1:
        return items[0] if items else ""
    return ", ".join(items[:-1]) + " and " + items[-1]


def workflow_completeness_check(proposal: Proposal) -> list[Issue]:
    """Generic stand-in for a bespoke completeness function per workflow: a
    workflow declares what it needs from the student beyond title/
    description via `asks_for` in workflows.yaml, and this checks
    payload.extra for each. Adding a new workflow that needs its own
    details is a YAML edit, not a new Python function.
    """
    wf = policy.workflow(proposal.type)
    if not wf.asks_for:
        return []
    extra = (proposal.payload or {}).get("extra") or {}
    missing = [item["label"] for item in wf.asks_for if not extra.get(item["key"])]
    if not missing:
        return []
    desk_id = wf.desks[0].desk if wf.desks else "registrar"
    return [Issue(
        desk=desk_id,
        message=f"Add {_join_and(missing)} — the desk can't act on this without it.",
        blocking=True,
    )]


# Workflow types whose routed desk is doing something other than clearing
# its own operational checklist (venue/budget/timing): general_query is
# answering a question, incident_report is responding to a hazard. Running
# a desk's event-oriented checklist against either is exactly what used to
# force "add a venue and time" onto a plain question — see the bug this
# was built to fix.
_SKIP_DESK_CHECKLIST = {"general_query", "incident_report"}


def verify(db, proposal: Proposal, steps: list[Step]) -> list[Issue]:
    issues = arithmetic_check(proposal)
    issues += date_check(proposal)
    issues += venue_conflict_check(db, proposal)
    issues += informal_completeness_check(proposal)
    issues += query_completeness_check(proposal)
    issues += workflow_completeness_check(proposal)
    if proposal.type not in _SKIP_DESK_CHECKLIST and steps:
        # Each desk's check is independent and read-only — run them
        # concurrently so a multi-desk workflow costs roughly the slowest
        # single check, not the sum of all of them (matters most when
        # llm.check is shelling out to a CLI per call, see core/llm.py).
        with ThreadPoolExecutor(max_workers=min(len(steps), 6)) as pool:
            for result in pool.map(
                lambda s: llm.check(proposal, policy.desk(s.desk_id).checks, desk_id=s.desk_id),
                steps,
            ):
                issues += result
    return sorted(issues, key=lambda i: not i.blocking)
