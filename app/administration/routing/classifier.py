"""The LLM's ONLY job in routing. It tags. It never decides."""
from app.core import llm
from app.core.models import Proposal
from app.core.policy import policy
from app.core.schemas import DeskGuess, Tags


def _mock_tags(proposal: Proposal) -> Tags:
    """The payload was already generated as structured data, so tagging it
    is a direct field mapping rather than re-inference — deterministic and
    high-confidence, same as a well-behaved classifier would be here.
    """
    payload = proposal.payload or {}
    return Tags(
        topic=payload.get("title") or proposal.type,
        budget=payload.get("budget_total") or 0,
        venue_required=bool(payload.get("venue_required")),
        external_guests=bool(payload.get("external_guests")),
        end_time=payload.get("end_time"),
        attendance=payload.get("attendance") or 0,
        confidence=0.95,
    )


def classify(proposal: Proposal) -> Tags:
    payload = proposal.payload or {}
    prompt = (
        f"Proposal type: {proposal.type}\n"
        f"Payload: {payload}\n\n"
        "Extract tags describing this proposal: topic (short phrase), budget "
        "(numeric total, 0 if none), venue_required (bool), external_guests "
        "(bool), end_time ('HH:MM' or null), attendance (int, 0 if unknown), "
        "and confidence (0-1, how sure you are these tags are correct)."
    )
    return llm.structured(
        system="You extract structured tags from campus administrative proposals. "
        "You classify only — you never decide which desks should review this.",
        prompt=prompt,
        schema=Tags,
        mock=lambda: _mock_tags(proposal),
    )


def _mock_query_desk(proposal: Proposal) -> DeskGuess:
    """Keyword-overlap match against each desk's title + responsibilities —
    deterministic stand-in for the LLM picking the closest functional desk.
    Title matches are weighted above responsibilities matches: a generic
    word like "club" turns up in several desks' prose, but only the desk
    actually named after it should win on that alone.
    """
    text = " ".join(str(v) for v in (proposal.payload or {}).values() if isinstance(v, str))
    words = {w.strip(".,?!:;") for w in text.lower().split() if len(w) > 3}
    best_id, best_score = "registrar", 0
    for d in policy.all_desks():
        title, resp = d.title.lower(), d.responsibilities.lower()
        score = 3 * sum(1 for w in words if w in title) + sum(1 for w in words if w in resp)
        if score > best_score:
            best_id, best_score = d.id, score
    return DeskGuess(desk_id=best_id, reasoning="keyword match (mock)")


def classify_query_desk(proposal: Proposal) -> DeskGuess:
    """For general_query proposals only: no chain, no logistics checklist —
    just the single desk best placed to answer the question, straight from
    the NITK Functional Desk Master."""
    desk_lines = "\n".join(f"- {d.id}: {d.title} — {d.responsibilities}" for d in policy.all_desks())
    payload = proposal.payload or {}
    return llm.structured(
        system="A student has asked a question or requested information — "
        "not an event, leave, or complaint, nothing to approve. Pick the "
        "single desk best placed to answer it, from the list given. Reply "
        "with that desk's exact id. If nothing fits well, use 'registrar'.",
        prompt=f"Desks:\n{desk_lines}\n\nStudent's question:\n{payload.get('title', '')}\n{payload.get('description', '')}",
        schema=DeskGuess,
        mock=lambda: _mock_query_desk(proposal),
    )
