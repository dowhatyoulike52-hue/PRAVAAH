"""Rules decide. Plain boolean logic over YAML `applies_when` expressions."""
from app.core.policy import Workflow, WorkflowDesk
from app.core.schemas import Tags


class _SafeContext(dict):
    """`applies_when` can reference any extra.* key a workflow relies on
    (e.g. leave_application's "days > 3") — but extra is best-effort
    extraction, so that key isn't guaranteed to exist. A bare NameError
    would take the whole routing call down; 0 is a safe, conservative
    stand-in for "we don't know" on a numeric/boolean comparison.
    """
    def __missing__(self, key):
        return 0


def evaluate(expr: str, context: dict) -> bool:
    if expr.strip() == "always":
        return True
    # Tags fields like end_time are optional — None would blow up a string
    # comparison (e.g. `end_time > '20:00'`) instead of just not matching.
    context = _SafeContext({k: ("" if v is None else v) for k, v in context.items()})
    return bool(eval(expr, {"__builtins__": {}}, context))  # noqa: S307 — trusted YAML, not user input


def select(tags: Tags, workflow: Workflow, extra: dict | None = None) -> list[WorkflowDesk]:
    context = tags.model_dump()
    if extra:
        context.update(extra)
    return [d for d in workflow.desks if evaluate(d.applies_when, context)]
