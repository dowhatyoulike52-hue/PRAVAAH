"""Leave application. Same engine, different YAML."""
from app.student.proposals.service import generate_proposal


def create_leave_application(db, inputs: dict, created_by: str = "demo_student"):
    return generate_proposal(db, inputs, workflow_id="leave_application", created_by=created_by)
