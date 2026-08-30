"""All /admin endpoints. Thin HTTP layer only — every function here calls
straight into a service.py; no logic lives here.
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.administration.analytics.service import gone_quiet, spof
from app.administration.inbox.service import approve, forward, queue, reject, reply
from app.administration.internal_requests.service import create_internal_request, sent_by
from app.administration.lifeline.service import history, steps
from app.administration.notices.service import post_notice
from app.administration.scheduler.jobs import fire_followups
from app.core.attachments import list_attachments
from app.core.db import get_db
from app.core.models import Proposal
from app.core.policy import policy

router = APIRouter(prefix="/admin", tags=["administration"])
templates = Jinja2Templates(directory="app/administration/ui/templates")

DEFAULT_DESK = "faculty_advisor"


def current_desk(request: Request) -> str:
    return request.cookies.get("pravaah_desk", DEFAULT_DESK)


def _desk_titles() -> dict:
    return {d.id: d.title for d in policy.all_desks()}


def _base_ctx(desk_id: str) -> dict:
    return {"desk_id": desk_id, "all_desks": policy.all_desks()}


@router.get("/switch-desk")
def switch_desk(desk_id: str):
    resp = RedirectResponse(url="/admin/inbox", status_code=303)
    resp.set_cookie("pravaah_desk", desk_id, max_age=60 * 60 * 24 * 30)
    return resp


@router.get("/", include_in_schema=False)
def admin_root():
    return RedirectResponse(url="/admin/inbox", status_code=303)


@router.get("/inbox", response_class=HTMLResponse)
def inbox_page(request: Request, desk_id: str = Depends(current_desk), db: Session = Depends(get_db)):
    ctx = _base_ctx(desk_id)
    ctx.update({"desk_title": policy.desk(desk_id).title, "queue": queue(db, desk_id)})
    return templates.TemplateResponse(request, "inbox.html", ctx)


@router.post("/proposals/{proposal_id}/approve")
async def approve_proposal(proposal_id: str, desk_id: str, request: Request, db: Session = Depends(get_db)):
    if not db.get(Proposal, proposal_id):
        raise HTTPException(404, "Proposal not found")
    form = await request.form()
    try:
        approve(db, proposal_id, desk_id, comment=form.get("comment") or None)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    if request.headers.get("hx-request"):
        return HTMLResponse("")
    return RedirectResponse(url=f"/admin/proposals/{proposal_id}", status_code=303)


@router.post("/proposals/{proposal_id}/reject")
async def reject_proposal(proposal_id: str, desk_id: str, request: Request, db: Session = Depends(get_db)):
    if not db.get(Proposal, proposal_id):
        raise HTTPException(404, "Proposal not found")
    form = await request.form()
    try:
        reject(db, proposal_id, desk_id, reason=form.get("reason", "No reason given"))
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    if request.headers.get("hx-request"):
        return HTMLResponse("")
    return RedirectResponse(url=f"/admin/proposals/{proposal_id}", status_code=303)


@router.post("/proposals/{proposal_id}/reply")
async def reply_proposal(proposal_id: str, desk_id: str, request: Request, db: Session = Depends(get_db)):
    if not db.get(Proposal, proposal_id):
        raise HTTPException(404, "Proposal not found")
    form = await request.form()
    message = (form.get("message") or "").strip()
    if not message:
        raise HTTPException(400, "Write a message first.")
    reply(db, proposal_id, desk_id, message)
    if request.headers.get("hx-request"):
        return HTMLResponse("")
    return RedirectResponse(url=f"/admin/proposals/{proposal_id}", status_code=303)


@router.post("/proposals/{proposal_id}/forward")
async def forward_proposal(proposal_id: str, desk_id: str, request: Request, db: Session = Depends(get_db)):
    if not db.get(Proposal, proposal_id):
        raise HTTPException(404, "Proposal not found")
    form = await request.form()
    to_desk = form.get("to_desk")
    note = (form.get("note") or "").strip() or None
    if not to_desk:
        raise HTTPException(400, "Pick a desk to forward to.")
    try:
        forward(db, proposal_id, desk_id, to_desk, note=note)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    if request.headers.get("hx-request"):
        return HTMLResponse("")
    return RedirectResponse(url=f"/admin/proposals/{proposal_id}", status_code=303)


@router.get("/proposals/{proposal_id}", response_class=HTMLResponse)
def proposal_detail(proposal_id: str, request: Request, desk_id: str = Depends(current_desk), db: Session = Depends(get_db)):
    p = db.get(Proposal, proposal_id)
    if not p:
        raise HTTPException(404, "Proposal not found")
    ctx = _base_ctx(desk_id)
    ctx.update({
        "p": p,
        "steps": steps(db, proposal_id),
        "events": history(db, proposal_id),
        "desk_titles": _desk_titles(),
        "attachments": list_attachments(db, proposal_id),
    })
    return templates.TemplateResponse(request, "detail.html", ctx)


@router.get("/new", response_class=HTMLResponse)
def new_request_form(request: Request, desk_id: str = Depends(current_desk)):
    ctx = _base_ctx(desk_id)
    return templates.TemplateResponse(request, "new_request.html", ctx)


@router.post("/new")
async def create_request(request: Request, desk_id: str = Depends(current_desk), db: Session = Depends(get_db)):
    form = await request.form()
    header = (form.get("header") or "").strip()
    description = form.get("description") or ""
    target_desk = form.get("target_desk")
    if not target_desk or target_desk == desk_id:
        raise HTTPException(400, "Pick a different desk to send this to.")
    p = create_internal_request(db, header=header, description=description, target_desk=target_desk, created_by_desk=desk_id)
    return RedirectResponse(url=f"/admin/proposals/{p.id}", status_code=303)


@router.get("/sent", response_class=HTMLResponse)
def sent_page(request: Request, desk_id: str = Depends(current_desk), db: Session = Depends(get_db)):
    ctx = _base_ctx(desk_id)
    ctx.update({"sent": sent_by(db, desk_id), "desk_titles": _desk_titles()})
    return templates.TemplateResponse(request, "sent.html", ctx)


@router.get("/notice", response_class=HTMLResponse)
def new_notice_form(request: Request, desk_id: str = Depends(current_desk)):
    ctx = _base_ctx(desk_id)
    return templates.TemplateResponse(request, "new_notice.html", ctx)


@router.post("/notice", response_class=HTMLResponse)
async def send_notice(request: Request, desk_id: str = Depends(current_desk), db: Session = Depends(get_db)):
    form = await request.form()
    message = (form.get("message") or "").strip()
    if not message:
        raise HTTPException(400, "Write a message first.")
    count = post_notice(db, desk_id, message)
    ctx = _base_ctx(desk_id)
    ctx["sent_count"] = count
    return templates.TemplateResponse(request, "new_notice.html", ctx)


@router.get("/analytics", response_class=HTMLResponse)
def analytics_page(request: Request, desk_id: str = Depends(current_desk), db: Session = Depends(get_db)):
    ctx = _base_ctx(desk_id)
    ctx.update({
        "spof_rows": spof(db),
        "gone_quiet_list": gone_quiet(db, days=3),
        "desk_titles": _desk_titles(),
        "followup_result": None,
    })
    return templates.TemplateResponse(request, "analytics.html", ctx)


@router.post("/scheduler/fire-followups")
def simulate_followups(db: Session = Depends(get_db)):
    fire_followups(db, force=True)
    return RedirectResponse(url="/admin/analytics", status_code=303)
