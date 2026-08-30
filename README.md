# PRAVAAH

**Proposal Routing, Verification & Analytics for Administrative Handling**

An AI-assisted campus administration system built for NITK: students describe what they need in plain language, PRAVAAH drafts a proper proposal, works out exactly who needs to review it and why, checks it before it's submitted, and gives administrators the tools to act on it — approve, reject, reply, forward, or broadcast — with nothing lost in translation back to the student.

---

## The problem

We measured this before we built it. Across 81,000 events in a real university's approval logs (BPI Challenge 2020, Eindhoven University of Technology), a decision takes **1.8 days inside a 69-day process**. Approvers hold **13%** of the time. The rest goes before anyone even reviews anything:

- Students not starting paperwork they don't know how to begin
- Rejections that take **1.7 days to notice** but only **2.4 hours to fix**
- **1 in 10** requests that go quiet and are never chased by anyone

Every existing system digitizes the *approval*. PRAVAAH is built for the other 87%.

---

## What it does

| | Feature |
|---|---|
| ① | **AI drafting** — a few casual lines become a properly-worded proposal, with the student's original wording preserved alongside it |
| ② | **Notifications & follow-ups** — every approval, rejection, reply, and forward reaches the student automatically; approved events get a pre-filled post-event report the moment their date passes |
| ③ | **Pre-submission verification** — deterministic checks (arithmetic, dates, venue conflicts) plus AI-driven, desk-specific checklists, run *before* a desk ever sees it |
| ④ | **Intelligent routing** — rules decide which desks review a proposal and why; the AI only tags, it never decides. Below-confidence classification expands the review chain, never contracts it |
| ⑤ | **Analytics** — where every proposal is, predicted clearance time, single points of failure, and what's gone quiet |

### Beyond the original scope

- **Seven request types**, not one generic form: event/activity permission, leave, club activity, hostel complaints, academic/faculty grievances, safety incident reports, and plain questions — each asking only for what it actually needs (declared in YAML, not hardcoded per type)
- **AI-assisted resubmission** — when a desk asks for more, PRAVAAH reads the original proposal *and* the feedback together, tells the student exactly what's still missing, and redrafts the whole thing as one coherent proposal rather than a note bolted on
- **Forward** — any desk can hand a proposal to whoever's actually the right person for it; replies reach the student automatically, no separate relay needed
- **Post Notice** — broadcast an announcement to every student directly, no proposal, no approval chain
- **Runs on a real model with zero API key** — auto-detects an `ANTHROPIC_API_KEY`, falls back to the local authenticated `claude` CLI session if one exists, and falls back again to deterministic mock logic if neither is available, so the whole system is fully demoable offline

---

## Try it

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
uvicorn app.main:app --reload
```

- Student side: **http://127.0.0.1:8000/student/** — switch users via the box in the nav bar (no auth, no signup)
- Desk side: **http://127.0.0.1:8000/admin/inbox** — switch desks via the dropdown in the nav bar

**Model backend:** set `ANTHROPIC_API_KEY` for the real API. Without one, PRAVAAH tries the local `claude` CLI (if you're running this inside an authenticated Claude Code session) before falling back to mock heuristics — see `app/core/llm.py` for exactly how that's decided, and force a specific one with `PRAVAAH_LLM_BACKEND=api|cli|mock`.

**Prove the logic without a browser:**
```bash
python scripts/demo_run.py
```
Walks proposal generation → routing → verification → approval → rejection → resubmission → analytics → follow-up generation in pure Python, no UI involved.

### A five-minute walkthrough

1. As a student, describe a request in a few plain sentences — no form-filling
2. Watch PRAVAAH draft it, route it (with reasons per desk), and flag issues before you submit
3. Switch to the desk it's routed to and approve, reject, reply, or forward it
4. Switch back — see the notification land, or (if rejected/queried) hit **Update & Resubmit** and watch PRAVAAH tell you exactly what's missing and redraft around your answer
5. Check `/admin/analytics` for where everything is and what's stuck

---

## How it's built

```
app/
├── core/            shared kernel — models, state machine, audit log, LLM client, policy loader
├── student/          proposal generation, verification, notifications, events, leave, club activities
└── administration/   routing, inbox (approve/reject/reply/forward), analytics, notices, scheduler

policies/
├── desks.yaml        the institutional desk master — who exists, what they check, their SLA
└── workflows.yaml     which desks a request type routes through, and what it needs from the student
```

**Design principles that hold the whole thing together:**

- **Rules decide, the AI assists.** The model classifies and drafts; which desks a proposal visits is plain boolean logic over YAML. A wrongly-added desk costs a day; a wrongly-skipped one is a governance failure — so low-confidence classification expands the chain, never contracts it.
- **One state machine, one audit log.** Every proposal state change goes through a single function that writes an event in the same breath — the audit trail is a structural guarantee, not a convention.
- **Policy lives in YAML, not code.** A new institution encodes its own hierarchy without a developer. A new request type declares what it needs from a student (`asks_for` in `workflows.yaml`) without a new completeness-check function.
- **Ragging/hazing reports bypass the AI entirely** — a hardcoded keyword match routes straight to the Anti-Ragging Committee. Deliberately not trusting a model with a statutory, confidential escalation is a stronger answer than claiming it handles it.
- **Nothing the model writes is trusted blind.** Every `extra` field it can populate is allowlisted per request type server-side — anything else it generates gets silently dropped before it reaches the database.

## Tech stack

FastAPI · SQLAlchemy (SQLite) · Pydantic · Jinja2 + HTMX · Tailwind (CDN) · Anthropic Claude — zero build step, zero Docker, zero npm.

## Honest limitations

- No real authentication — a cookie-based role switcher stands in, by design, for a hackathon build
- The mock/CLI fallback paths are pattern-based and cost-bounded stand-ins for a real API key, not a substitute for one in production
- Gone-quiet proposals are visible on the analytics dashboard but don't yet push a reminder to the desk sitting on them
- SQLite is the right choice for this write pattern today; a real deployment would move to Postgres for concurrent writes



Presentation PPT: https://claude.ai/code/artifact/6c4d5dc7-66b5-4385-9641-6358c0db684d

Demo Video:- https://drive.google.com/file/d/1gYouDn2H3bmwC6G3esbHAoCjWfFnhWOp/view?usp=drive_link













