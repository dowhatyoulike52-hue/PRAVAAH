from app.core.policy import WorkflowDesk


def order(desks: list[WorkflowDesk]) -> list[WorkflowDesk]:
    return sorted(desks, key=lambda d: d.order)
