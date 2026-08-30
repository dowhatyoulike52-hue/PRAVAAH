"""The routing engine. Ties classifier (LLM tags) + selector (rules) +
ordering together, and hard-codes the one case that must never touch the
LLM at all.

Failure direction: low confidence EXPANDS the chain, never contracts it.
A wrongly-added desk costs a day; a wrongly-skipped Dean is a governance
failure.
"""
from app.administration.routing.classifier import classify, classify_query_desk
from app.administration.routing.ordering import order
from app.administration.routing.selector import select
from app.core.audit import audit
from app.core.models import Proposal, Step
from app.core.policy import policy

CONFIDENCE_THRESHOLD = 0.7

RAGGING_KEYWORDS = ["ragging", "hazing", "senior harassment"]


def _proposal_text(proposal: Proposal) -> str:
    payload = proposal.payload or {}
    return " ".join(str(v) for v in payload.values() if isinstance(v, str))


def route(db, proposal: Proposal) -> list[Step]:
    # Statutory, confidential, deliberately not AI-routed.
    if any(k in _proposal_text(proposal).lower() for k in RAGGING_KEYWORDS):
        steps = [
            Step(
                proposal_id=proposal.id,
                desk_id="anti_ragging_committee",
                order_index=1,
                why_selected="Statutory: keyword match, AI bypassed",
            )
        ]
        db.add_all(steps)
        audit(db, proposal, action="ROUTED", detail="ragging keyword bypass -> anti_ragging_committee")
        db.commit()
        return steps

    # A question has no logistics chain to route — one desk, not a sequence.
    # Never goes through Tags/select/order, which are built for the
    # applies_when desk-chain workflows in workflows.yaml.
    if proposal.type == "general_query":
        guess = classify_query_desk(proposal)
        desk_id = guess.desk_id if guess.desk_id in {d.id for d in policy.all_desks()} else "registrar"
        why = "Best-matching desk for this query"
        if guess.reasoning:
            why += f" ({guess.reasoning})"
        steps = [Step(proposal_id=proposal.id, desk_id=desk_id, order_index=1, why_selected=why)]
        db.add_all(steps)
        audit(db, proposal, action="ROUTED", detail=f"query -> {desk_id}")
        db.commit()
        return steps

    workflow = policy.workflow(proposal.type)
    tags = classify(proposal)

    if tags.confidence < CONFIDENCE_THRESHOLD:
        chosen = list(workflow.desks)  # low confidence -> FULL chain, never fewer
    else:
        chosen = select(tags, workflow, extra=(proposal.payload or {}).get("extra"))

    steps = [
        Step(
            proposal_id=proposal.id,
            desk_id=d.desk,
            order_index=d.order,
            why_selected=d.applies_when,
        )
        for d in order(chosen)
    ]
    db.add_all(steps)
    audit(
        db,
        proposal,
        action="ROUTED",
        detail=f"confidence={tags.confidence:.2f} desks={[s.desk_id for s in steps]}",
    )
    db.commit()
    return steps
