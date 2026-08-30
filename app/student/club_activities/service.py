"""Club activity submission (club leaders). Same engine, different YAML."""
from app.student.proposals.service import generate_proposal


def create_club_activity(db, inputs: dict, created_by: str = "demo_student"):
    return generate_proposal(db, inputs, workflow_id="club_activity", created_by=created_by)
