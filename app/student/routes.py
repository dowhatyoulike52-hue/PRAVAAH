"""All /student endpoints. Thin HTTP layer only — every function here calls
straight into a service.py; no logic lives here.
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.administration.lifeline.service import history
from app.administration.routing.service import route
from app.core.attachments import list_attachments, save_attachment
from app.core.db import get_db
from app.core.models import Proposal, Step
from app.core.policy import policy
from app.core.state_machine import resubmit, submit
from app.student.events.service import broadcast_scheduled, create_informal_event
from app.student.notifications.service import inbox, mark_read, unread_count
from app.student.proposals.service import derive_revision_needs, generate_general_proposal, redraft_proposal
from app.student.verification.service import verify

router = APIRouter(prefix="/student", tags=["student"])
templates = Jinja2Templates(directory="app/student/ui/templates")

DEFAULT_USER = "student1@campus.edu"


def current_user(request: Request) -> str:
    return request.cookies.get("pravaah_user", DEFAULT_USER)


def _desk_titles() -> dict:
    return {d.id: d.title for d in policy.all_desks()}


def _get_proposal(db: Session, proposal_id: str) -> Proposal:
    p = db.get(Proposal, proposal_id)
    if not p:
        raise HTTPException(404, "Proposal not found")
    return p


def _feedback_context(db: Session, p: Proposal) -> tuple[str, str] | tuple[None, None]:
    """The reviewer feedback to revise against, and which desk it's from:
    the rejection reason if rejected, else the current desk's latest
    message if one is waiting on a reply, else nothing to revise."""
    if p.state == "REJECTED":
        steps = db.execute(
            select(Step).where(Step.proposal_id == p.id, Step.status == "REJECTED").order_by(Step.order_index)
        ).scalars().all()
        if steps:
            last = steps[-1]
            return last.reason or "No reason given.", last.desk_id
    elif p.current_desk:
        replies = [e for e in history(db, p.id) if e.action == "REPLIED" and e.actor == p.current_desk]
        if replies:
            return replies[-1].detail or "", p.current_desk
    return None, None


@router.get("/switch-user")
def switch_user(user: str):
    resp = RedirectResponse(url="/student/", status_code=303)
    resp.set_cookie("pravaah_user", user, max_age=60 * 60 * 24 * 30)
    return resp


@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request, user: str = Depends(current_user), db: Session = Depends(get_db)):
    proposals = db.execute(
        select(Proposal).where(Proposal.created_by == user).order_by(Proposal.created_at.desc())
    ).scalars().all()
    notes = inbox(db, user)[:10]
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {"user": user, "proposals": proposals, "notifications": notes},
    )


@router.get("/notifications/badge", response_class=HTMLResponse)
def notifications_badge(request: Request, user: str, db: Session = Depends(get_db)):
    return templates.TemplateResponse(
        request, "_notif_badge.html", {"count": unread_count(db, user)}
    )


@router.get("/notifications/{notification_id}/open")
def open_notification(notification_id: str, db: Session = Depends(get_db)):
    n = mark_read(db, notification_id)
    if n and n.proposal_id:
        return RedirectResponse(url=f"/student/proposals/{n.proposal_id}")
    return RedirectResponse(url="/student/")


@router.get("/new", response_class=HTMLResponse)
def new_proposal_form(request: Request, user: str = Depends(current_user)):
    return templates.TemplateResponse(request, "new_proposal.html", {"user": user})


@router.post("/new")
async def create_proposal(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    category = form.get("category") or "general"
    user = form.get("user") or DEFAULT_USER
    description = form.get("description") or ""
    header = (form.get("header") or "").strip()

    if category == "informal":
        p = create_informal_event(db, {"description": description}, created_by=user)
    else:
        p = generate_general_proposal(db, header=header, description=description, created_by=user)

    for f in form.getlist("attachments"):
        if getattr(f, "filename", ""):
            await save_attachment(db, p.id, f, uploaded_by=user)

    return RedirectResponse(url=f"/student/proposals/{p.id}/review", status_code=303)


@router.post("/proposals/{proposal_id}/attachments")
async def add_attachments(proposal_id: str, request: Request, user: str = Depends(current_user), db: Session = Depends(get_db)):
    p = _get_proposal(db, proposal_id)
    form = await request.form()
    for f in form.getlist("attachments"):
        if getattr(f, "filename", ""):
            await save_attachment(db, p.id, f, uploaded_by=user)
    next_url = form.get("next") or f"/student/proposals/{p.id}"
    return RedirectResponse(url=next_url, status_code=303)


@router.get("/proposals/{proposal_id}/review", response_class=HTMLResponse)
def review_proposal(proposal_id: str, request: Request, user: str = Depends(current_user), db: Session = Depends(get_db)):
    p = _get_proposal(db, proposal_id)
    if p.state != "DRAFT":
        return RedirectResponse(url=f"/student/proposals/{p.id}", status_code=303)

    existing = db.execute(select(Step).where(Step.proposal_id == p.id)).scalars().all()
    steps = existing if existing else route(db, p)
    issues = verify(db, p, steps)

    return templates.TemplateResponse(
        request,
        "review.html",
        {
            "user": user, "p": p, "steps": steps, "issues": issues,
            "desk_titles": _desk_titles(), "attachments": list_attachments(db, p.id),
        },
    )


@router.get("/proposals/{proposal_id}/edit", response_class=HTMLResponse)
def edit_proposal_form(proposal_id: str, request: Request, user: str = Depends(current_user), db: Session = Depends(get_db)):
    p = _get_proposal(db, proposal_id)
    return templates.TemplateResponse(request, "edit_proposal.html", {"user": user, "p": p})


@router.post("/proposals/{proposal_id}/edit")
async def edit_proposal(proposal_id: str, request: Request, db: Session = Depends(get_db)):
    p = _get_proposal(db, proposal_id)
    form = await request.form()
    data = dict(form)

    payload = dict(p.payload or {})
    payload["title"] = data.get("title") or payload.get("title")
    payload["description"] = data.get("description") or payload.get("description")
    extra = dict(payload.get("extra") or {})

    def _set_or_clear(key: str):
        val = (data.get(key) or "").strip()
        if val:
            extra[key] = val
        else:
            extra.pop(key, None)

    if p.type == "leave_application":
        extra["days"] = int(data.get("days") or 0)
    elif p.type == "hostel_complaint":
        if "room" in data:
            _set_or_clear("room")
        if "severity" in data:
            extra["severity"] = data.get("severity") or "low"
    elif p.type == "academic_matter":
        for key in ("batch", "course", "current_faculty"):
            if key in data:
                _set_or_clear(key)
    elif p.type == "incident_report":
        for key in ("location", "incident_time"):
            if key in data:
                _set_or_clear(key)
    elif p.type != "general_query":
        # Only the event-style form submits these — leave payload alone for
        # workflow types (leave/hostel/academic/incident/query) that never
        # show it.
        payload["venue"] = data.get("venue") or None
        payload["venue_required"] = bool(payload["venue"])
        payload["event_date"] = data.get("event_date") or None
        payload["start_time"] = data.get("start_time") or None
        payload["end_time"] = data.get("end_time") or None
        payload["attendance"] = int(data.get("attendance") or 0)
        payload["budget_total"] = float(data.get("budget_total") or 0)
        payload["sponsor_name"] = data.get("sponsor_name") or None
        payload["sponsor_amount"] = float(data.get("sponsor_amount") or 0)
        payload["faculty_coordinator"] = data.get("faculty_coordinator") or None
        payload["faculty_department"] = data.get("faculty_department") or None
        payload["external_guests"] = data.get("external_guests") == "true"

    payload["extra"] = extra
    p.payload = payload
    p.title = payload["title"]
    db.commit()

    return RedirectResponse(url=f"/student/proposals/{p.id}/review", status_code=303)


@router.post("/proposals/{proposal_id}/submit")
def submit_proposal(proposal_id: str, db: Session = Depends(get_db)):
    p = _get_proposal(db, proposal_id)
    if p.type == "informal_event":
        # No desk ever reviews these — unlike every other workflow, blocking
        # issues here are a hard gate, not just a nudge, since submitting
        # broadcasts straight to every student with nothing left to catch it.
        existing_steps = db.execute(select(Step).where(Step.proposal_id == p.id)).scalars().all()
        if any(i.blocking for i in verify(db, p, existing_steps)):
            return RedirectResponse(url=f"/student/proposals/{p.id}/review", status_code=303)
    submit(db, p)
    if p.type == "informal_event" and p.state == "APPROVED":
        broadcast_scheduled(db, p)
    return RedirectResponse(url=f"/student/proposals/{p.id}", status_code=303)


@router.post("/proposals/{proposal_id}/resubmit")
def resubmit_proposal(proposal_id: str, db: Session = Depends(get_db)):
    p = _get_proposal(db, proposal_id)
    resubmit(db, p)
    return RedirectResponse(url=f"/student/proposals/{p.id}", status_code=303)


@router.get("/proposals/{proposal_id}/revise", response_class=HTMLResponse)
def revise_proposal_form(proposal_id: str, request: Request, user: str = Depends(current_user), db: Session = Depends(get_db)):
    p = _get_proposal(db, proposal_id)
    feedback, from_desk = _feedback_context(db, p)
    if not feedback:
        return RedirectResponse(url=f"/student/proposals/{p.id}", status_code=303)
    needs = derive_revision_needs(p, feedback)
    return templates.TemplateResponse(
        request,
        "revise.html",
        {
            "user": user, "p": p, "feedback": feedback,
            "from_desk_title": policy.desk(from_desk).title, "needs": needs,
        },
    )


@router.post("/proposals/{proposal_id}/revise")
async def revise_proposal(proposal_id: str, request: Request, db: Session = Depends(get_db)):
    p = _get_proposal(db, proposal_id)
    feedback, _ = _feedback_context(db, p)
    if not feedback:
        return RedirectResponse(url=f"/student/proposals/{p.id}", status_code=303)
    form = await request.form()
    additional_info = (form.get("additional_info") or "").strip()
    redraft_proposal(db, p, feedback=feedback, additional_info=additional_info)
    if p.state == "REJECTED":
        resubmit(db, p)
    return RedirectResponse(url=f"/student/proposals/{p.id}", status_code=303)


@router.get("/proposals/{proposal_id}", response_class=HTMLResponse)
def proposal_detail(proposal_id: str, request: Request, user: str = Depends(current_user), db: Session = Depends(get_db)):
    p = _get_proposal(db, proposal_id)
    steps = db.execute(select(Step).where(Step.proposal_id == p.id).order_by(Step.order_index)).scalars().all()
    return templates.TemplateResponse(
        request,
        "detail.html",
        {
            "user": user, "p": p, "steps": steps, "desk_titles": _desk_titles(),
            "attachments": list_attachments(db, p.id), "events": history(db, p.id),
        },
    )
