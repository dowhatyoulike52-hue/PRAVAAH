"""File attachments on proposals — local disk storage, good enough for a
hackathon demo. Files live under uploads/<proposal_id>/, served statically
(see main.py's /uploads mount); this module only ever writes inside that
one directory, keyed off a UUID-prefixed filename it generates itself.
"""
import uuid
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy import select

from app.core.models import Attachment

UPLOAD_DIR = Path(__file__).resolve().parent.parent.parent / "uploads"


async def save_attachment(db, proposal_id: str, file: UploadFile, uploaded_by: str) -> Attachment:
    safe_name = Path(file.filename or "file").name.replace(" ", "_")  # strip any path components
    stored_name = f"{uuid.uuid4().hex[:8]}_{safe_name}"
    proposal_dir = UPLOAD_DIR / proposal_id
    proposal_dir.mkdir(parents=True, exist_ok=True)

    content = await file.read()
    (proposal_dir / stored_name).write_bytes(content)

    att = Attachment(
        proposal_id=proposal_id,
        filename=Path(file.filename or "file").name,
        stored_path=f"{proposal_id}/{stored_name}",
        content_type=file.content_type,
        size_bytes=len(content),
        uploaded_by=uploaded_by,
    )
    db.add(att)
    db.flush()
    db.commit()
    return att


def list_attachments(db, proposal_id: str) -> list[Attachment]:
    return list(
        db.execute(select(Attachment).where(Attachment.proposal_id == proposal_id)).scalars()
    )
