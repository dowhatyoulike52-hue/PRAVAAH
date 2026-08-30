"""Loads + parses policies/*.yaml.

YAML rather than code: an adopting institution encodes its own hierarchy
without a developer, and the chain is diffable + reviewable by whoever
actually owns the rules.
"""
from dataclasses import dataclass, field
from pathlib import Path

import yaml

POLICIES_DIR = Path(__file__).resolve().parent.parent.parent / "policies"


@dataclass
class Desk:
    id: str
    title: str
    responsibilities: str = ""
    checks: list[str] = field(default_factory=list)
    sla_days: int = 1


@dataclass
class WorkflowDesk:
    desk: str
    applies_when: str
    order: int


@dataclass
class Workflow:
    id: str
    label: str
    desks: list[WorkflowDesk]
    deadline_field: str | None = None
    follow_up: dict | None = None
    # What this workflow needs from the student beyond title/description,
    # as {key, label} pairs checked against payload.extra — declared here
    # instead of a bespoke completeness-check function per workflow, so a
    # new workflow type asks for what it needs with a YAML edit, not code.
    asks_for: list[dict] = field(default_factory=list)


class _Policy:
    def __init__(self):
        self._desks: dict[str, Desk] = {}
        self._workflows: dict[str, Workflow] = {}
        self._load()

    def _load(self):
        with open(POLICIES_DIR / "desks.yaml", encoding="utf-8") as f:
            raw_desks = yaml.safe_load(f)["desks"]
        for d in raw_desks:
            desk = Desk(
                id=d["id"],
                title=d["title"],
                responsibilities=d.get("responsibilities", ""),
                checks=d.get("checks", []),
                sla_days=d.get("sla_days", 1),
            )
            self._desks[desk.id] = desk

        with open(POLICIES_DIR / "workflows.yaml", encoding="utf-8") as f:
            raw_workflows = yaml.safe_load(f)["workflows"]
        for w in raw_workflows:
            desks = [
                WorkflowDesk(desk=wd["desk"], applies_when=str(wd["applies_when"]), order=wd["order"])
                for wd in w["desks"]
            ]
            workflow = Workflow(
                id=w["id"],
                label=w["label"],
                desks=desks,
                deadline_field=w.get("deadline_field"),
                follow_up=w.get("follow_up"),
                asks_for=w.get("asks_for", []),
            )
            self._workflows[workflow.id] = workflow

    def desk(self, desk_id: str) -> Desk:
        return self._desks[desk_id]

    def all_desks(self) -> list[Desk]:
        return list(self._desks.values())

    def workflow(self, workflow_id: str) -> Workflow:
        return self._workflows[workflow_id]

    def all_workflows(self) -> list[Workflow]:
        return list(self._workflows.values())

    def reload(self):
        self._desks.clear()
        self._workflows.clear()
        self._load()


policy = _Policy()
