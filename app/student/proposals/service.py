"""① AI proposal generation. The LLM drafts; nothing here decides routing
or verification — those are separate services with their own rules.

The student just describes what they want in plain language — one
`description` string. The real LLM reads that directly. In MOCK_MODE
(text_extract.py) does the same job with regex + fuzzy date parsing —
good enough for a demo, not a substitute for the real model.
"""
import json
import re

from app.core import llm, text_extract
from app.core.audit import audit
from app.core.models import Proposal
from app.core.policy import Workflow, policy
from app.core.schemas import BudgetItem, ProposalPayload, RevisionNeeds, WorkflowGuess

LEAVE_RE = re.compile(r"(?i:\b(sick|medical|casual)?\s?leave\b|\bdays?\s+off\b|\babsen(?:t|ce)\b)")
HOSTEL_RE = re.compile(r"(?i:\bhostel\b|\bwarden\b|\bmess\b|\broommate\b)")
CLUB_ACTIVITY_RE = re.compile(r"(?i:\bclub activity\b|\bactivity report\b|\bactivity submission\b)")
# A question, not a request for permission/logistics — "how do I join",
# "what skills are required", "am I eligible", etc. Checked after the more
# specific categories above, but before falling back to event_permission —
# otherwise every query gets force-fit into the venue/date/budget chain
# (see verification/service.py and routing/classifier.py for the rest of
# the fix).
GENERAL_QUERY_RE = re.compile(
    r"(?i:\bhow (?:do|can|does) i\b|\bhow to\b|\bwhat (?:is|are)\b|\bwho do i\b|"
    r"\bwhom do i\b|\bwhere do i\b|\beligib\w*\b|\brequirements?\b|\bwant to join\b|"
    r"\bhow (?:do|does) (?:one|it) work\b|\bcan i\b|\bprocess for\b|\?)"
)
# A course/faculty/curriculum matter — "change our physics faculty", "she's
# just reading out the ppt", "request a recheck" — needs which batch and
# course it concerns, not venue/budget/sponsor. Checked before the generic
# query pattern so an actionable academic complaint doesn't get read as a
# mere question.
ACADEMIC_RE = re.compile(
    r"(?i:\b(?:faculty|professor|teacher|instructor)\b.{0,40}\b(?:change|complain\w*|poor|"
    r"bad|isn'?t teaching|not teaching|just reading)\b|"
    r"\bchange (?:the |our |my )?(?:\w+\s+){0,2}(?:instructor|professor|teacher|faculty)\b|"
    r"\bteaching quality\b|\breading out the (?:ppt|slides|notes)\b|"
    r"\brevaluation\b|\brecheck\w* (?:of )?(?:my )?(?:answer )?script\b|"
    r"\bbacklog\b|\bcondonation\b|\bcredit transfer\b|\bbranch change\b|"
    r"\battendance shortage\b|\bcurriculum\b|\bsyllabus\b|\bgrad(?:e|ing) dispute\b)"
)
# A hazard/danger/safety incident to report — not a question, not an event.
# Checked before GENERAL_QUERY_RE: "we encountered a possible snake" isn't
# phrased as a question at all, but it's also not general_query (nothing
# to answer, something to respond to).
INCIDENT_RE = re.compile(
    r"(?i:\bsnake\b|\bsighting\b|\bspotted\b|\bencountered\b|\bfire\b|\bsmoke\b|"
    r"\bgas leak\b|\binjur\w*\b|\baccident\b|\bhazard\w*\b|"
    r"\bsuspicious (?:person|activity|package|individual)\b|"
    r"\bstructural (?:damage|crack)\b|\bexposed wir\w*\b|\belectric(?:al)? (?:shock|hazard)\b|"
    r"\bemergency\b|\bintruder\b)"
)

# The model's structured JSON output is not otherwise validated against a
# closed schema for extra.* (it's a free dict, by design, so new workflows
# don't need a Pydantic change) — this is the actual guard, not the prompt
# asking nicely. Whatever the model adds beyond this list gets dropped
# before it ever reaches the database. This is what stopped a real leak: a
# CLI-backend call once invented `reported_by` populated with an unrelated
# email pulled from ambient session context, not anything the student
# wrote — never trust generated `extra` content, always allowlist it.
_ALLOWED_EXTRA_KEYS: dict[str, set[str]] = {
    "event_permission": set(),
    "post_event_report": set(),
    "informal_event": set(),
    "club_activity": set(),
    "general_query": set(),
    "leave_application": {"days"},
    "hostel_complaint": {"room", "severity"},
    "academic_matter": {"batch", "course", "current_faculty"},
    "incident_report": {"location", "incident_time"},
}


def _sanitize_extra(workflow_id: str, extra: dict) -> dict:
    allowed = _ALLOWED_EXTRA_KEYS.get(workflow_id, set())
    return {k: v for k, v in (extra or {}).items() if k in allowed}


_KNOWN_INPUT_KEYS = {
    "title", "description", "activity", "budget_total", "budget_items",
    "sponsor_name", "sponsor_amount", "venue", "venue_required", "event_date",
    "start_time", "end_time", "external_guests", "attendance",
    "expected_attendance", "faculty_coordinator", "faculty_department", "club",
}


def _mock_payload(inputs: dict, wf: Workflow) -> ProposalPayload:
    """Extracts structured fields from the student's free-text description.
    Explicit keys in `inputs` (if any caller still passes them) win over
    what's extracted from the text.
    """
    text = inputs.get("description") or inputs.get("activity") or ""
    x = text_extract.extract(text)

    venue = inputs.get("venue") or x["venue"]
    leader = inputs.get("club") or x["leader"]
    title = inputs.get("title") or (f"{leader} — {wf.label}" if leader else wf.label)

    budget_items = [
        BudgetItem(**bi) if isinstance(bi, dict) else bi for bi in (inputs.get("budget_items") or [])
    ]

    extra = {k: v for k, v in inputs.items() if k not in _KNOWN_INPUT_KEYS}
    if wf.id == "leave_application" and x["days"] is not None:
        extra["days"] = x["days"]
    if wf.id == "hostel_complaint":
        if x["room"]:
            extra["room"] = x["room"]
        extra["severity"] = x["severity"]
    if wf.id == "academic_matter":
        if x["batch"]:
            extra["batch"] = x["batch"]
        if x["course"]:
            extra["course"] = x["course"]
        if x["current_faculty"]:
            extra["current_faculty"] = x["current_faculty"]
    if wf.id == "incident_report":
        # Reuses the same venue/time extraction event_permission relies on
        # — "location" and "incident_time" are just this domain's names
        # for the same two things, not new heuristics to maintain.
        if venue:
            extra["location"] = venue
        if x["start_time"]:
            extra["incident_time"] = x["start_time"]

    return ProposalPayload(
        title=title,
        description=text or f"Auto-drafted {wf.label}.",
        budget_total=inputs.get("budget_total", x["budget_total"]) or 0,
        budget_items=budget_items,
        sponsor_name=inputs.get("sponsor_name") or x["sponsor_name"],
        sponsor_amount=inputs.get("sponsor_amount", x["sponsor_amount"]) or 0,
        venue=venue,
        venue_required=bool(inputs.get("venue_required", bool(venue))),
        event_date=inputs.get("event_date") or x["event_date"],
        start_time=inputs.get("start_time") or x["start_time"],
        end_time=inputs.get("end_time") or x["end_time"],
        external_guests=bool(inputs.get("external_guests", x["external_guests"])),
        attendance=inputs.get("attendance", x["attendance"]) or 0,
        faculty_coordinator=inputs.get("faculty_coordinator") or x["faculty_coordinator"],
        faculty_department=inputs.get("faculty_department") or x["faculty_department"],
        extra=extra,
    )


def _mock_classify_workflow(text: str) -> str:
    if LEAVE_RE.search(text):
        return "leave_application"
    if HOSTEL_RE.search(text):
        return "hostel_complaint"
    if CLUB_ACTIVITY_RE.search(text):
        return "club_activity"
    if ACADEMIC_RE.search(text):
        return "academic_matter"
    if INCIDENT_RE.search(text):
        return "incident_report"
    if GENERAL_QUERY_RE.search(text):
        return "general_query"
    return "event_permission"


def classify_workflow(header: str, description: str) -> str:
    """Which official workflow a 'general' request belongs to. The student
    never picks this directly — they give a header + free-text description
    and this decides event_permission vs leave_application vs club_activity
    vs hostel_complaint. Informal events skip this entirely (separate
    category, see events/service.py)."""
    text = f"{header}\n{description}"
    guess = llm.structured(
        system="You classify a student's administrative request into exactly "
        "one workflow: event_permission (organizing an event/activity that "
        "needs permission), leave_application (requesting leave/absence), "
        "club_activity (a routine club activity submission or report, not a "
        "one-off event), hostel_complaint (a hostel-related issue), "
        "academic_matter (anything about a course, faculty, or curriculum — "
        "requesting a faculty/instructor change, a complaint about teaching, "
        "a recheck/revaluation, backlog, credit transfer, branch change, or "
        "similar — this is NEVER an event_permission even if the student "
        "mentions wanting a meeting about it), incident_report (reporting a "
        "hazard, danger, or safety/security incident that needs a prompt "
        "response — an animal sighting, fire, injury, suspicious person, "
        "structural or electrical hazard, and similar — this is NOT a "
        "question and NEVER general_query, even though nothing needs "
        "'approval' in the usual sense: a report of something dangerous or "
        "wrong is incident_report), or general_query (an actual QUESTION "
        "seeking information, with nothing to report and nothing to "
        "approve — e.g. 'how do I join a club', 'what are the eligibility "
        "criteria for X', 'who do I contact about Y'). If the student isn't "
        "asking for permission for anything concrete and isn't reporting a "
        "hazard, it's general_query, never event_permission. Pick the "
        "closest match — never invent a new category.",
        prompt=f"Header: {header}\nDescription: {description}",
        schema=WorkflowGuess,
        mock=lambda: WorkflowGuess(workflow_id=_mock_classify_workflow(text)),
    )
    return guess.workflow_id


def generate_general_proposal(db, header: str, description: str, created_by: str = "demo_student") -> Proposal:
    workflow_id = classify_workflow(header, description)
    inputs = {"description": description}
    if header:
        inputs["title"] = header
    return generate_proposal(db, inputs=inputs, workflow_id=workflow_id, created_by=created_by)


def generate_proposal(db, inputs: dict, workflow_id: str, created_by: str = "demo_student") -> Proposal:
    wf = policy.workflow(workflow_id)
    system = (
        "You draft campus administrative proposals for students from a short, "
        "often casual free-text description — sometimes just one or two "
        "sentences. Read past the phrasing to the actual underlying request: "
        "a few casual lines can carry a completely well-formed ask, and your "
        "job is to understand it, not just template it. Output structured "
        "JSON only.\n\n"
        "Write `description` as a clear, properly-worded 1-3 sentence formal "
        "proposal in complete sentences — state what's being requested and "
        "why, in a register an administrative desk can act on directly. Do "
        "not just copy the student's raw wording into it.\n\n"
        "Fill in every field you can reasonably infer from the text; leave "
        "the rest at defaults rather than inventing facts you weren't given "
        "— an empty field the student can fill in is better than a wrong "
        "guess a desk will act on. Everything you write must come from the "
        "student's own message below — never from anything else you might "
        "know or have access to. In particular, never invent or fill in a "
        "name, email, or other personal detail that the student didn't "
        "themselves state in their message, and never add extra.* keys "
        "beyond the ones explicitly named for this workflow."
    )
    if wf.asks_for:
        # Generic, YAML-driven: any workflow that declares what it needs
        # (policies/workflows.yaml: asks_for) gets this for free — a new
        # workflow type doesn't need its own prompt text to be understood.
        asks = "; ".join(f"extra.{item['key']} — {item['label']}" for item in wf.asks_for)
        system += (
            f" This kind of request specifically needs, if the student "
            f"states them: {asks}. Leave any of these unset rather than "
            f"guessing if the student didn't say — that's exactly what "
            f"gets asked back to them before submission."
        )
    if wf.id == "leave_application":
        # Routing reads extra.days to decide whether this needs HOD (>3
        # days) or Establishment (>7 days) on top of the Faculty Advisor —
        # compute it even when the student never states a number outright
        # ("skip class Friday and Monday" is 2 days), so the desk chain
        # doesn't silently default to the shortest one for lack of a digit.
        system += (
            " Set extra.days to the number of days of leave, computed from "
            "whatever the student gave you — explicit dates, a date range, "
            "or named days (e.g. 'Friday and Monday' is 2). Always set it "
            "to your best estimate rather than leaving it unset."
        )
    if wf.id == "hostel_complaint":
        # Routing reads extra.severity to decide whether this needs to reach
        # Dean, Student Welfare on top of routine hostel administration — a
        # roommate conduct/safety complaint (smoking, harassment, substance
        # use, repeated rule violations) is 'high'; a preference/comfort
        # issue (noisy mess, wanting a different room) is 'low'.
        system += (
            " Set extra.severity to 'high' if the complaint involves safety, "
            "harassment, substance use, or a rule violation being reported on "
            "someone else — otherwise 'low'."
        )
    if wf.id == "academic_matter":
        system += (
            " extra.batch means the batch, year, or semester (e.g. '2024 "
            "batch', '3rd year', '5th semester'). extra.current_faculty is "
            "only a real name — 'she'/'he'/'the professor' doesn't count. "
            "Do not fill in venue, budget, or event_date for this — none of "
            "it applies."
        )
    if wf.id == "incident_report":
        system += (
            " extra.location is where on campus it happened; extra."
            "incident_time is roughly when, in 'HH:MM' 24-hour form if a "
            "specific time is given, otherwise a plain phrase like "
            "'this morning' if that's all the student said. Do not fill in "
            "venue, budget, attendance, or sponsor for this — none of it "
            "applies, this is a hazard report, not an event."
        )
    payload = llm.structured(
        system=system,
        prompt=f"Draft a {wf.label}. Student's request: {inputs.get('description', inputs)}",
        schema=ProposalPayload,
        mock=lambda: _mock_payload(inputs, wf),
    )
    payload.extra = _sanitize_extra(workflow_id, payload.extra)
    # Keep what the student actually typed alongside the drafted version —
    # both so nothing is lost to the LLM's rewrite and so the student can
    # see what changed.
    if inputs.get("description"):
        payload.extra["raw_request"] = inputs["description"]
    deadline = getattr(payload, wf.deadline_field, None) if wf.deadline_field else None

    p = Proposal(
        type=workflow_id,
        title=payload.title,
        payload=payload.model_dump(),
        created_by=created_by,
        state="DRAFT",
        deadline_date=deadline,
    )
    db.add(p)
    db.flush()
    audit(db, p, actor=created_by, actor_type="STUDENT", action="GENERATED")
    db.commit()
    return p


def _mock_revision_needs(feedback: str) -> list[str]:
    """Best-effort stand-in when there's no model to actually read the
    feedback: split it into clauses rather than returning nothing."""
    parts = re.split(r"\band\b|,|;", feedback)
    return [p.strip().rstrip(".") for p in parts if p.strip()]


def derive_revision_needs(proposal: Proposal, feedback: str) -> list[str]:
    """What the student still needs to provide, read from the ENTIRE
    context — the proposal as already drafted, plus the desk's actual
    feedback — rather than the student having to parse the message
    themselves. This is what a resubmit button hands the student before
    they write anything."""
    return llm.structured(
        system="A campus reviewing desk sent feedback on a student's "
        "proposal instead of approving it outright. Read the proposal "
        "that was already drafted and the feedback together, and list the "
        "concrete, specific pieces of information the student still needs "
        "to provide — each a short, plain-language item they can directly "
        "answer. Don't restate anything already in the proposal, and don't "
        "invent requirements the feedback didn't actually raise.",
        prompt=f"Proposal already drafted:\n{json.dumps(proposal.payload)}\n\n"
        f"Feedback from the reviewing desk:\n{feedback}",
        schema=RevisionNeeds,
        mock=lambda: RevisionNeeds(needed=_mock_revision_needs(feedback)),
    ).needed


def redraft_proposal(db, proposal: Proposal, feedback: str, additional_info: str) -> Proposal:
    """Merges reviewer feedback and the student's response to it into the
    proposal — the whole context (original draft, what was asked, what the
    student just added) goes back through drafting, so the result reads as
    one coherent proposal rather than a note bolted onto the old one.
    """
    old_payload = proposal.payload or {}

    def _mock():
        merged_description = old_payload.get("description", "")
        if additional_info:
            merged_description = f"{merged_description}\n\nAdditional details: {additional_info}".strip()
        data = dict(old_payload)
        data["description"] = merged_description
        return ProposalPayload.model_validate(data)

    payload = llm.structured(
        system="You are redrafting a campus administrative proposal after "
        "reviewer feedback. Merge the original proposal, the feedback, and "
        "the student's response into one coherent, properly-worded "
        "proposal — integrate the new information into the description "
        "rather than appending it as a note. Keep every field the original "
        "had unless the new information changes it. Output structured "
        "JSON only.",
        prompt=f"Original proposal (JSON):\n{json.dumps(old_payload)}\n\n"
        f"Reviewer feedback:\n{feedback}\n\nStudent's response:\n{additional_info}",
        schema=ProposalPayload,
        mock=_mock,
    )
    # Defensive merge, not a trust-fall: keep every prior extra.* key the
    # redraft didn't explicitly address (severity, room, batch, ...) rather
    # than letting an incomplete model response silently drop them — and
    # sanitize the model's fresh extra the same way generation does, so a
    # redraft can't smuggle in a hallucinated key generation itself blocks.
    merged_extra = dict(old_payload.get("extra") or {})
    merged_extra.update(_sanitize_extra(proposal.type, payload.extra))
    merged_extra["revision_note"] = additional_info
    payload.extra = merged_extra

    proposal.payload = payload.model_dump()
    proposal.title = payload.title
    db.commit()
    audit(db, proposal, actor=proposal.created_by, actor_type="STUDENT", action="REVISED", detail=additional_info)
    db.commit()
    return proposal
