"""Mounts both routers, nothing else."""
from datetime import datetime

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.administration.routes import router as administration_router
from app.administration.scheduler.jobs import fire_followups
from app.core.attachments import UPLOAD_DIR
from app.core.db import SessionLocal, create_all
from app.student.routes import router as student_router

app = FastAPI(title="PRAVAAH")
scheduler = BackgroundScheduler()


def _run_followups_job():
    """The real reminder: an approved proposal whose event has passed its
    follow-up due date gets its post-event report drafted and the student
    notified, with no one having to click "Simulate". Runs alongside the
    manual button (used for demos) — idempotent, since fire_followups skips
    any proposal that already has a follow-up child."""
    db = SessionLocal()
    try:
        fire_followups(db, force=False)
    finally:
        db.close()

UPLOAD_DIR.mkdir(exist_ok=True)

app.mount("/student/static", StaticFiles(directory="app/student/ui/static"), name="student-static")
app.mount("/admin/static", StaticFiles(directory="app/administration/ui/static"), name="admin-static")
app.mount("/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")

app.include_router(student_router)
app.include_router(administration_router)


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/student/")


@app.on_event("startup")
def on_startup():
    create_all()
    scheduler.add_job(_run_followups_job, "interval", minutes=30, next_run_time=datetime.utcnow())
    scheduler.start()


@app.on_event("shutdown")
def on_shutdown():
    scheduler.shutdown(wait=False)
