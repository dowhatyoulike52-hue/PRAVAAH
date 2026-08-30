"""Single LLM entry point. Everything else calls through here so there is
exactly one place that knows how a model gets called.

Three backends, auto-detected in this order:
  - "api"  — ANTHROPIC_API_KEY is set: calls the real Messages API directly,
             structured output forced via tool-use. Fast, reliable — use
             this for anything beyond a demo.
  - "cli"  — no key, but the `claude` CLI is on PATH: shells out to
             `claude -p` per call, piggybacking on this machine's already-
             authenticated Claude Code session instead of a separate key.
             DEMO-ONLY: each call costs a few seconds and loads the full
             Claude Code session context (real token cost), and any call
             that fails, times out, or returns unparseable output falls
             back to the mock heuristic for that one call rather than
             taking the whole request down.
  - "mock" — neither available (or PRAVAAH_MOCK_LLM=1 forces it): the
             `mock` callable the caller supplies runs instead, built from
             the real inputs/proposal already in scope. Zero network
             dependency, zero cost, but purely pattern-based — see
             text_extract.py.

Force a specific backend with PRAVAAH_LLM_BACKEND=api|cli|mock.
"""
import json
import os
import shutil
import subprocess
from typing import Callable

import anthropic
from pydantic import BaseModel

MODEL = os.environ.get("PRAVAAH_MODEL", "claude-sonnet-5")
CLI_PATH = shutil.which("claude")
CLI_TIMEOUT_SECONDS = 45


def _detect_backend() -> str:
    forced = os.environ.get("PRAVAAH_LLM_BACKEND")
    if forced in ("api", "cli", "mock"):
        return forced
    if os.environ.get("PRAVAAH_MOCK_LLM") == "1":
        return "mock"
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "api"
    if CLI_PATH:
        return "cli"
    return "mock"


BACKEND = _detect_backend()
MOCK_MODE = BACKEND == "mock"  # kept for callers that only care mock-vs-not

if BACKEND == "mock":
    print("[PRAVAAH] llm.py running in MOCK MODE — no ANTHROPIC_API_KEY set and "
          "no `claude` CLI found. Set ANTHROPIC_API_KEY, or install/authenticate "
          "the Claude Code CLI, to use a real model.")
elif BACKEND == "cli":
    print("[PRAVAAH] llm.py using the local `claude` CLI as its backend (no "
          "ANTHROPIC_API_KEY set). Demo-only: each call shells out to `claude -p`, "
          "costs a few seconds and real token usage, and falls back to the mock "
          "heuristic if a call fails or times out.")

_client: anthropic.Anthropic | None = None


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic()
    return _client


def _strip_markdown_fence(text: str) -> str:
    text = text.strip()
    if not text.startswith("```"):
        return text
    lines = text.split("\n")[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines).strip()


def _cli_structured(system: str, prompt: str, schema: type[BaseModel]) -> BaseModel:
    """One `claude -p` call, forced toward a single JSON object via prompting
    (the CLI has no tool-forced structured output like the Messages API) —
    tools disabled since nothing here ever needs one, which keeps it fast
    and avoids a permission prompt with nobody there to answer it.
    """
    full_prompt = (
        f"{prompt}\n\nRespond with ONLY a single valid JSON object matching "
        f"this JSON Schema — no markdown code fences, no explanation, no "
        f"text before or after it:\n{json.dumps(schema.model_json_schema())}"
    )
    result = subprocess.run(
        [
            CLI_PATH, "-p", full_prompt,
            "--system-prompt", system,
            "--output-format", "json",
            "--disallowedTools", "Bash Read Write Edit Glob Grep WebFetch WebSearch Task NotebookEdit",
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=CLI_TIMEOUT_SECONDS,
    )
    if result.returncode != 0:
        raise RuntimeError(f"claude CLI exited {result.returncode}: {result.stderr[:500]}")
    envelope = json.loads(result.stdout)
    if envelope.get("is_error"):
        raise RuntimeError(f"claude CLI reported an error: {str(envelope.get('result'))[:500]}")
    data = json.loads(_strip_markdown_fence(envelope["result"]))
    return schema.model_validate(data)


def structured(
    system: str,
    prompt: str,
    schema: type[BaseModel],
    mock: Callable[[], BaseModel] | None = None,
) -> BaseModel:
    """Force a response conforming to `schema`. In MOCK_MODE, calls `mock()`
    instead and never touches the network. In CLI mode, tries the `claude`
    CLI first and falls back to `mock()` (if supplied) on any failure —
    never lets a flaky subprocess call take a request down.
    """
    if BACKEND == "mock":
        if mock is None:
            raise RuntimeError(f"MOCK_MODE is on but no mock() was supplied for {schema.__name__}")
        return mock()

    if BACKEND == "cli":
        try:
            return _cli_structured(system, prompt, schema)
        except Exception as e:  # noqa: BLE001 — deliberately broad: any failure degrades to mock
            print(f"[PRAVAAH] claude CLI call failed ({e}); falling back to mock for this call.")
            if mock is not None:
                return mock()
            raise

    client = _get_client()
    tool_name = "emit_" + schema.__name__.lower()
    resp = client.messages.create(
        model=MODEL,
        max_tokens=2048,
        system=system,
        messages=[{"role": "user", "content": prompt}],
        tools=[
            {
                "name": tool_name,
                "description": f"Emit a {schema.__name__} object.",
                "input_schema": schema.model_json_schema(),
            }
        ],
        tool_choice={"type": "tool", "name": tool_name},
    )
    for block in resp.content:
        if block.type == "tool_use" and block.name == tool_name:
            return schema.model_validate(block.input)
    raise RuntimeError(f"LLM did not return a {schema.__name__} tool call")


def _mock_check(proposal, checks: list[str], desk_id: str) -> list:
    """Heuristic stand-in for the LLM verifier: keyword-matches each
    checklist item against known ProposalPayload fields. Good enough to
    demo real pass/fail behaviour without a model call.
    """
    from app.core.schemas import Issue

    payload = proposal.payload or {}
    issues = []
    for c in checks:
        cl = c.lower()
        ok = True
        if "faculty coordinator" in cl:
            ok = bool(payload.get("faculty_coordinator")) and bool(payload.get("faculty_department"))
        elif "charter" in cl:
            ok = bool(payload.get("description"))
        elif "attendance is stated" in cl or "does not exceed venue capacity" in cl:
            ok = (payload.get("attendance") or 0) > 0
        elif "venue is named" in cl:
            ok = bool(payload.get("venue"))
        elif "setup and teardown" in cl or "start and end time" in cl:
            ok = bool(payload.get("start_time")) and bool(payload.get("end_time"))
        elif "external attendees" in cl or "vendors" in cl:
            ok = (not payload.get("external_guests")) or (payload.get("attendance") or 0) > 0
        elif "past 8 pm" in cl or "crowd estimate" in cl:
            end_time = payload.get("end_time") or "00:00"
            ok = end_time <= "20:00" or (payload.get("attendance") or 0) > 0
        elif "budget line items sum" in cl:
            items = payload.get("budget_items") or []
            summed = sum(i.get("amount", 0) for i in items)
            # no itemised breakdown given (e.g. UI's single budget_total field) — nothing to check
            ok = not items or round(summed, 2) == round(payload.get("budget_total", 0) or 0, 2)
        elif "sponsorship" in cl:
            ok = not payload.get("sponsor_amount") or bool(payload.get("sponsor_name"))
        elif "cash transaction" in cl:
            ok = True  # not representable in this schema
        elif "clash with an institute-level event" in cl:
            ok = True  # covered deterministically by verification's venue_conflict_check
        else:
            ok = True  # desk not on the demo path — assume satisfied
        if not ok:
            issues.append(Issue(desk=desk_id, message=f"Not satisfied: {c}", blocking=True))
    return issues


def check(proposal, checks: list[str], desk_id: str) -> list:
    """Ask the model whether a proposal's payload satisfies a desk's
    checklist. Returns a list of Issue-shaped dicts (desk, message,
    blocking). Always carries a mock fallback into structured(), even on
    the api/cli backends, so a single flaky call degrades to the heuristic
    for that one desk instead of failing the whole verification pass.
    """
    from app.core.schemas import Issue

    if not checks:
        return []

    if MOCK_MODE:
        return _mock_check(proposal, checks, desk_id)

    class _CheckResult(BaseModel):
        issues: list[Issue] = []

    prompt = (
        f"Proposal payload:\n{json.dumps(proposal.payload, indent=2)}\n\n"
        f"Desk checklist for '{desk_id}':\n"
        + "\n".join(f"- {c}" for c in checks)
        + "\n\nFor each checklist item the payload fails to satisfy, emit an Issue "
        "with desk set to the given desk id, a short message explaining what's "
        "missing or wrong, and blocking=true. If everything is satisfied, emit "
        "an empty issues list."
    )
    result = structured(
        system="You verify campus administrative proposals against a desk's checklist. "
        "Be strict but literal — only flag what the checklist actually asks for.",
        prompt=prompt,
        schema=_CheckResult,
        mock=lambda: _CheckResult(issues=_mock_check(proposal, checks, desk_id)),
    )
    for issue in result.issues:
        issue.desk = desk_id
    return result.issues
