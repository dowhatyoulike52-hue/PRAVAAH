# CLAUDE.md — PRAVAAH

**Hackathon build. Under 12 hours. 6 people.**

Read this fully before writing code.

---

# PART 0 — SCOPE, SETTLED

**Dropped:** calendar, assignments, class schedules, club directory, campus event aggregation. None fed the core product.

**Kept — the five core features:**
| | Feature | Lives in |
|---|---|---|
| ① | AI proposal generation | `student/proposals/` |
| ② | Notifications + trigger-driven pre-filled drafts | `student/notifications/` + `administration/scheduler/` |
| ③ | Pre-submission verification | `student/verification/` |
| ④ | Intelligent routing | `administration/routing/` |
| ⑤ | Analysis, prediction, SPOF, gone-quiet | `administration/analytics/` |

**Kept as workflow types** — these are YAML entries, not features. Each costs ~20 minutes and proves the engine generalises:
- Informal event creation (student-initiated)
- Leave application
- Club activity submission (club leaders)


**UI is basic.** Functional, clean, unstyled beyond Tailwind defaults. The demo sells the logic, not the design.

---

# PART 1 — THE DEMO PATH IS THE SPEC

If it's not on this path, it doesn't get built.

```
 1. Student logs in (role switcher) → dashboard
 2. "New Proposal" → answers 6 questions
 3. ① AI generates a complete structured proposal
 4. ④ Routing shows: "Accounts → Venue → DSW, in that order" + WHY each
 5. ③ Pre-submission check runs THOSE SPECIFIC DESKS' rules
       → flags 2 issues → student fixes them
 6. Submit
 7. ADMIN view → Accounts desk approves (one click)
 8. Venue desk REJECTS with a reason
 9. ② Student: instant notification, reason inline, one-click resubmit
10. Resubmit → clears all desks
11. ⑤ Admin analytics: where everything is, predicted clearance,
       SPOF chart, gone-quiet list
12. ② "Simulate: event date passed" → post-event report auto-generated,
       PRE-FILLED from the approved proposal, pushed to the student
```

**Step 12 is the closer.** It attacks the largest measured delay and nobody else will have it.

---

# PART 2 — FOLDER STRUCTURE

```
pravaah/
├── app/
│   ├── main.py                      [P1]  mounts both routers, nothing else
│   │
│   ├── core/                        [P1]  SHARED KERNEL — both sides import this
│   │   ├── models.py                      SQLAlchemy tables
│   │   ├── schemas.py                     Pydantic — the contract between layers
│   │   ├── db.py                          engine, session, create_all
│   │   ├── state_machine.py               THE ONLY place proposal state changes
│   │   ├── audit.py                       writes Event rows
│   │   ├── llm.py                         single Anthropic client wrapper
│   │   └── policy.py                      loads + parses policies/*.yaml
│   │
│   ├── student/
│   │   ├── routes.py                [P5]  all /student endpoints
│   │   ├── proposals/               [P2]  ① generation
│   │   │   └── service.py
│   │   ├── verification/            [P2]  ③ pre-submission checks
│   │   │   └── service.py
│   │   ├── notifications/           [P4]  ② inbox + polling
│   │   │   └── service.py
│   │   ├── events/                  [P5]  informal event creation
│   │   │   └── service.py
│   │   ├── leave/                   [P5]  leave application
│   │   │   └── service.py
│   │   ├── club_activities/         [P5]  club leader submissions
│   │   │   └── service.py
│   │   └── ui/                      [P5]  templates/ + static/
│   │
│   └── administration/
│       ├── routes.py                [P6]  all /admin endpoints
│       ├── routing/                 [P3]  ④ THE ROUTING ENGINE
│       │   ├── classifier.py              LLM: tags only, never decisions
│       │   ├── selector.py                rules: which desks apply
│       │   └── ordering.py                rules: what order
│       ├── inbox/                   [P6]  desk approve / reject
│       │   └── service.py
│       ├── lifeline/                [P6]  proposal history
│       │   └── service.py
│       ├── analytics/               [P4]  ⑤ SPOF, prediction, gone-quiet
│       │   └── service.py
│       ├── scheduler/               [P4]  ② trigger-driven follow-ups
│       │   └── jobs.py
│       └── ui/                      [P6]  templates/ + static/
│
├── policies/
│   ├── desks.yaml                   [P3]
│   └── workflows.yaml               [P3]
├── scripts/
│   ├── seed.py                      [P4]
│   └── demo_run.py                  [P1]  walks the demo path with NO UI
├── docs/CODEBASE.md                       generated at the end — see Part 8
└── pravaah.db
```

**Every feature folder has a `service.py` holding pure functions.** No FastAPI imports inside `service.py` — it takes a session and arguments, returns data. `routes.py` is the only file that knows about HTTP. This is what makes the logic testable before any UI exists, and it's what lets teammates work on UI and logic simultaneously without collisions.

---

# PART 3 — BUILD ORDER: LOGIC FIRST, UI LAST

**Claude Code: build every `service.py` and the entire `core/` before writing a single template.**

Prove the logic works through `scripts/demo_run.py`, which walks the full demo path in pure Python and prints each step:

```python
# scripts/demo_run.py — the demo path with no browser involved
def main():
    db = SessionLocal()

    p = generate_proposal(db, inputs={...}, workflow="event_permission")
    print(f"① Generated: {p.title}")

    steps = route(db, p)
    print(f"④ Routed to: {[s.desk_id for s in steps]}")
    for s in steps:
        print(f"    {s.desk_id} because {s.reason}")

    issues = verify(db, p, steps)
    print(f"③ Found {len(issues)} issues:")
    for i in issues:
        print(f"    [{i.desk}] {i.message}")

    submit(db, p)
    approve(db, p, desk="accounts")
    reject(db, p, desk="venue_incharge", reason="Venue booked that evening")
    print(f"② Notifications: {unread_count(db, p.created_by)}")

    resubmit(db, p); approve_all(db, p)
    print(f"⑤ Analytics: {spof(db)}, predicted: {predict(db, p)}")

    child = fire_followups(db, force=True)
    print(f"② Follow-up generated, pre-filled: {child.payload['budget_total']}")

if __name__ == "__main__":
    main()
```

**When `python scripts/demo_run.py` prints all twelve steps correctly, the project is functionally done.** Everything after that is presentation.

## The integration pass

Teammates build UI in `student/ui/` and `administration/ui/` against the endpoint contract in `routes.py`. When they're finished:

1. Read every template in both `ui/` folders
2. Read both `routes.py` files
3. For each template, confirm the context variables it expects are actually supplied
4. For each form POST, confirm a matching endpoint exists with matching field names
5. For each HTMX attribute, confirm the target endpoint returns a fragment, not a full page
6. Fix mismatches **in `routes.py`, not in the templates** — the UI is the teammates' work; adapt around it
7. Run `demo_run.py` again to confirm nothing broke

---

# PART 4 — DATA MODEL

```python
Proposal:
    id, type              # matches a workflows.yaml id
    title, payload        # JSON — all form fields, no schema churn
    created_by, state     # DRAFT|IN_REVIEW|APPROVED|REJECTED|GONE_QUIET
    current_desk          # null when the ball is with the applicant
    created_at, deadline_date
    parent_id             # links a follow-up to its parent

Step:
    id, proposal_id, desk_id, order_index
    status                # PENDING|APPROVED|REJECTED
    reason, why_selected  # "budget > 0" — shown in the routing preview
    arrived_at, acted_at

Event:                    # APPEND-ONLY — powers all analytics
    id, proposal_id, actor, actor_type   # STUDENT|DESK|SYSTEM
    action, detail, timestamp

Notification:
    id, user_id, proposal_id, message, read, created_at

CampusEvent:              # venue conflict source
    id, title, venue, start, end, created_by, proposal_id
```

---

# PART 5 — THE POLICY FILES (P3, start now)

`policies/desks.yaml`:

```yaml
desks:
  - id: faculty_advisor
    title: "Faculty Advisor"
    responsibilities: >
      Confirms the club is genuinely running this, that it fits the club's
      charter, and that a faculty member takes responsibility.
    checks:                    # ← becomes the ③ pre-submission checklist
      - "A faculty coordinator is named with a department"
      - "The activity matches the club's stated charter"
      - "Expected attendance is stated"
    sla_days: 2

  - id: accounts
    title: "Accounts Section"
    responsibilities: >
      Verifies budget arithmetic, sponsor compliance, and available funds
      under the club's sanctioned allocation.
    checks:
      - "Budget line items sum to the stated total"
      - "Any external sponsorship names the sponsor and amount"
      - "No cash transaction exceeds Rs 5000"
    sla_days: 3

  - id: venue_incharge
    title: "Venue In-charge"
    responsibilities: "Owns physical spaces. Confirms availability and capacity."
    checks:
      - "Venue is named and free on the requested date"
      - "Expected attendance does not exceed venue capacity"
      - "Setup and teardown times are stated"
    sla_days: 2

  - id: security
    title: "Security Office"
    responsibilities: "External entry, crowd safety, late-night activity."
    checks:
      - "External attendees or vendors are listed with entry times"
      - "Events past 8 PM state an end time and crowd estimate"
    sla_days: 1

  - id: dsw
    title: "Dean, Student Welfare"
    responsibilities: "Final institutional approval for student activities."
    checks:
      - "Event does not clash with an institute-level event"
    sla_days: 3
```

`policies/workflows.yaml`:

```yaml
workflows:
  - id: event_permission
    label: "Event / Activity Permission"
    deadline_field: event_date
    desks:
      - { desk: faculty_advisor, applies_when: always,                order: 1 }
      - { desk: accounts,        applies_when: "budget > 0",          order: 2 }
      - { desk: venue_incharge,  applies_when: "venue_required",      order: 3 }
      - { desk: security,        applies_when: "external_guests or end_time > '20:00'", order: 4 }
      - { desk: dsw,             applies_when: always,                order: 5 }
    follow_up:
      trigger: event_date + 2 days
      workflow: post_event_report
      prefill_from: parent

  - id: post_event_report
    label: "Post-Event Report & Settlement"
    desks:
      - { desk: faculty_advisor, applies_when: always, order: 1 }
      - { desk: accounts,        applies_when: always, order: 2 }

  - id: informal_event
    label: "Informal Student Event"
    deadline_field: event_date
    desks:
      - { desk: venue_incharge, applies_when: "venue_required", order: 1 }
      - { desk: dsw,            applies_when: "attendance > 50", order: 2 }

  - id: leave_application
    label: "Leave Application"
    desks:
      - { desk: faculty_advisor, applies_when: always,     order: 1 }
      - { desk: hod,             applies_when: "days > 3", order: 2 }

  - id: club_activity
    label: "Club Activity Submission"
    desks:
      - { desk: faculty_advisor, applies_when: always,       order: 1 }
      - { desk: accounts,        applies_when: "budget > 0", order: 2 }

  - id: hostel_complaint
    label: "Hostel Complaint"
    desks:
      - { desk: caretaker, applies_when: always,              order: 1 }
      - { desk: warden,    applies_when: "severity == 'high'", order: 2 }
```
The actual data of the real desks and their responsibilities will be stored in preview.md so go through it.

---

# PART 6 — THE CORE LOGIC

### ① Generation — `student/proposals/service.py`
```python
def generate_proposal(db, inputs, workflow_id):
    wf = policy.workflow(workflow_id)
    payload = llm.structured(
        system="You draft campus administrative proposals. Output JSON only.",
        prompt=f"Draft a {wf.label}. Inputs: {inputs}",
        schema=ProposalPayload,
    )
    p = Proposal(type=workflow_id, payload=payload, state="DRAFT", ...)
    db.add(p); audit(db, p, actor_type="SYSTEM", action="GENERATED")
    return p
```

### ④ Routing — `administration/routing/`
```python
# classifier.py — the LLM's ONLY job. It tags. It never decides.
def classify(proposal) -> Tags:
    return llm.structured(prompt=..., schema=Tags)
    # Tags: topic, budget, venue_required, external_guests, end_time, attendance

# selector.py — rules decide
def select(tags, workflow):
    return [d for d in workflow.desks if evaluate(d.applies_when, tags)]

# ordering.py
def order(desks):
    return sorted(desks, key=lambda d: d.order)

def route(db, proposal):
    tags  = classify(proposal)
    if tags.confidence < 0.7:
        chosen = workflow.desks            # low confidence → FULL chain, never fewer
    else:
        chosen = select(tags, workflow)
    steps = [Step(desk_id=d.desk, order_index=d.order,
                  why_selected=d.applies_when) for d in order(chosen)]
    db.add_all(steps); audit(db, proposal, action="ROUTED", detail=...)
    return steps
```

**Note the failure direction:** low confidence expands the chain, never contracts it. A wrongly-added desk costs a day; a wrongly-skipped Dean is a governance failure. Say this on stage.

### ⚠️ Ragging — hard-coded, bypasses the LLM
```python
RAGGING_KEYWORDS = ["ragging", "hazing", "senior harassment"]

def route(db, proposal):
    if any(k in proposal.text().lower() for k in RAGGING_KEYWORDS):
        return [Step(desk_id="anti_ragging_committee", order_index=1,
                     why_selected="Statutory: keyword match, AI bypassed")]
    ...
```
Legally mandated destination, confidential. Deliberately not using AI here is a **stronger** answer under questioning than claiming the model handles it.

### ③ Verification — `student/verification/service.py`
```python
def verify(db, proposal, steps):
    issues  = arithmetic_check(proposal)         # deterministic, never the LLM
    issues += date_check(proposal)
    issues += venue_conflict_check(db, proposal) # queries CampusEvent
    for s in steps:
        desk = policy.desk(s.desk_id)
        issues += llm.check(proposal, desk.checks, desk_id=desk.id)
    return sorted(issues, key=lambda i: not i.blocking)
```

### ⑤ Analytics — `administration/analytics/service.py`
```python
def where_is_it(p):     return p.current_desk or "WITH APPLICANT"

def predict(db, p):
    remaining = [s for s in p.steps if s.status == "PENDING"]
    return sum(median_dwell(db, s.desk_id) or policy.desk(s.desk_id).sla_days
               for s in remaining)

def spof(db):   # appearance rate x median dwell
    return [(d.id, appearance_rate(db, d.id), median_dwell(db, d.id))
            for d in policy.all_desks()]

def gone_quiet(db, days=3):
    return db.query(Proposal).filter(
        Proposal.state == "IN_REVIEW",
        Proposal.current_desk.is_(None),
        last_event_age(Proposal) > days).all()
```

### ② Follow-ups — `administration/scheduler/jobs.py`
```python
def fire_followups(db, force=False):
    for p in approved_with_followups(db):
        if force or datetime.now() >= p.followup_due():
            child = Proposal(type=wf.follow_up.workflow,
                             payload=prefill_from(p),   # ← THE KEY LINE
                             parent_id=p.id, state="DRAFT")
            notify(db, p.created_by, "Your post-event report is ready — review and submit")
```
Add a **"Simulate: event date passed"** button. Never wait on a real timer in front of judges.

---

# PART 7 — TIMELINE

| | Owner | 0–2 | 2–6 | 6–9 |
|---|---|---|---|---|
| **P1** | Core | models, db, state machine, audit, `demo_run.py` | lifecycle functions | integration support |
| **P2** | AI | llm.py, ① generation | ③ verification | prompt tuning |
| **P3** | Rules | both YAML files | ④ routing engine | extra workflows |
| **P4** | Data | seed ~200 proposals | ⑤ analytics | ② notifications + scheduler |
| **P5** | Student UI | wait for P1 → student services | student templates | polish |
| **P6** | Admin UI | role switcher, admin shell | inbox, lifeline | analytics views |

| Hour | |
|---|---|
| 0–0.5 | Everyone clones and runs. P3 starts YAML immediately. |
| 2 | **Checkpoint 1** — `core/` merged, everyone pulls |
| 5 | **Checkpoint 2** — `demo_run.py` prints steps 1–8 |
| 8 | **Checkpoint 3** — `demo_run.py` prints all 12 · integration pass begins |
| 9 | **FEATURE FREEZE** |
| 9–10.5 | seed good data · rehearse twice out loud |
| 10.5–11 | **record a backup video** |
| 11–12 | buffer |

**P1 ships `core/` by hour 2.** Everyone is blocked until then.
**P6 owns the demo** and is the only person who declares it done.

Stack: `fastapi uvicorn sqlalchemy pydantic jinja2 pyyaml apscheduler anthropic`. SQLite, HTMX + Tailwind from CDN. No Docker, no Postgres, no npm, no build step.

---

# PART 8 — Q&A PREPARATION

**This is a judged metric. Read this section before the pitch.**

## Task for Claude Code at hour 9

Generate `docs/CODEBASE.md` containing:
1. A file-by-file map — every module, what it does, in one line
2. A traced walkthrough of one proposal through every function it touches, in order, with file:line references
3. Every design decision below, restated against the actual code as written
4. The three weakest points in the codebase and what you'd fix with another day

Then verbally walk each team member through the module they did **not** build. Everyone must be able to answer for the whole system.

## The architecture, and why

**Q: Why rules-first instead of letting the AI decide the chain?**
The LLM outputs `Tags` — topic, budget band, venue needed, external guests. That's classification. Which desks apply is `evaluate(applies_when, tags)`, plain boolean logic over YAML. So the AI can be wrong about a *tag* and the worst outcome is one extra desk; it can never skip a statutory approver. Below 0.7 confidence we route the **full** chain rather than a shorter one — the failure direction is deliberately toward more oversight, not less. This is the answer to the single most likely question you'll get.

**Q: Why is `state_machine.py` the only place state changes?**
Every transition writes an `Event` row in the same function. If state could change anywhere, the audit log would be best-effort and the analytics would silently drift from reality. One choke point makes "every state change is logged" a structural guarantee rather than a convention people remember to follow.

**Q: Why an append-only Event log instead of analytics tables?**
Every metric — delay attribution, dwell time, SPOF, gone-quiet, prediction — is a query over one table. Nothing needs recomputing when we add a metric, and history can't be rewritten, which is what makes it usable for audit and RTI. It's also why adding a new analytic during the hackathon costs a query rather than a migration.

**Q: Why is `payload` a JSON column?**
An event permission and a leave application share almost no fields. Relational columns would mean either a table per workflow type or a wide sparse table. JSON means adding a seventh workflow type is a YAML edit with zero schema change. The trade-off we accept: no database-level constraints on payload contents — which is exactly why validation lives in Pydantic and the rules engine instead.

**Q: Why split `student/` and `administration/`?**
They're different bounded contexts. Different actors, different access patterns, different vocabulary — a student has "my proposals," a desk has "my queue." Splitting by actor rather than by technical layer means a feature lives in one folder instead of being smeared across `models/`, `views/`, `controllers/`. It also let six people work in parallel with almost no file collisions, which mattered more than elegance at this scale.

**Q: Then why `core/` shared between them?**
Shared kernel. Both sides need the same `Proposal`, the same state machine, the same audit guarantee. Duplicating models per side would let them drift, and a drifted data model is the one bug you cannot recover from mid-hackathon. Rule: `core/` imports nothing from `student/` or `administration/`; both of those import from `core/`. Dependencies point one way only.

**Q: Why is routing in `administration/` when students see the preview?**
Routing is an institutional decision, not a student one — the policy graph belongs to the administration. Students *view* the result through a read-only call. Putting it on the student side would imply students influence their own routing, which is exactly the governance property we don't want.

**Q: Why YAML for the policy graph rather than code?**
An adopting institution has to encode its own hierarchy without a developer. YAML is readable by a registrar, diffable in version control, and reviewable by the people who actually own the rules. It's the entire basis of the "one config file away from any institute" claim — that claim would be false if the chains were Python.

**Q: Why SQLite?**
Zero operational setup, and our write pattern is low-concurrency single-writer, which is squarely inside SQLite's design envelope. Because everything goes through SQLAlchemy, moving to Postgres is a connection-string change. For production we'd move — for concurrent writes and pgvector — but choosing it now would have cost setup time across six machines and bought nothing a judge can observe.

**Q: Why no vector database for policy compliance?**
Each desk has five to ten rules. That's an enumerable list, not a corpus. Retrieval over ten items adds latency, an embedding dependency, and a new failure mode to solve a problem we don't have. We pass the desk's rules into the prompt directly. If a rulebook grew to hundreds of clauses, pgvector is the right answer — the interface wouldn't change.

**Q: Why FastAPI + Jinja + HTMX rather than React?**
One language across the stack, no build step, no npm, and server-rendered HTML means state lives in the database rather than being mirrored in a client store. HTMX gives partial updates without a framework. For a form-and-workflow application this is genuinely the right shape, not just the fast one.

**Q: What does Pydantic actually buy you?**
One `ProposalPayload` model does three jobs: it validates the HTTP request, it's the schema the LLM must conform to via structured output, and it's what the verifier checks. Generation and validation cannot drift apart, because they're the same object.

**Q: Why sequential approvals when parallel would be faster?**
We tested it. In the BPI 2020 data, Administration → Budget Owner showed zero order reversals in 1,658 instances — those steps are genuinely dependent. The most optimistic parallelisation estimate recovered about 1.2% of median case duration. We dropped a feature because the data said it wasn't worth building.

**Q: What breaks first at scale?**
SQLite on concurrent writes. Then the per-desk LLM verification calls, which are sequential and would need batching or caching. Neither is architectural — both are swaps behind existing interfaces.

**Q: What's the weakest part right now?**
Say it honestly: the classifier is untested against adversarial input, the seed data is synthetic, and gone-quiet detection uses a fixed 3-day threshold that should be per-desk. Naming real weaknesses is more credible than claiming there are none, and it usually ends that line of questioning.

## Every number, and where it came from

All from BPI Challenge 2020 — 81,092 events, 6,426 cases, Eindhoven University of Technology travel and expense approvals, analysed with pandas.

| Claim | Value |
|---|---|
| Approval time inside total | 1.8 days of 69.1 |
| Approver share of attributed time | 12.9% |
| Applicant share | 30.4% |
| Largest single transition | 46.4% of applicant time |
| Rejection notice vs fix time | 1.7 days vs 2.4 hours |
| Cases going quiet | 10.4% (15.2% of case-time) |
| Cases rejected at least once | 28.8% |
| Repeat rejections at the same desk | 80% |
| Parallelisation recovery | ~1.2% |

**If asked whether campus behaves the same:** we validated the *mechanism*, not the constants. Task-initiation latency, same-gatekeeper rejection and abandonment are behavioural and organisational, so they transfer. Absolute dwell times will differ. That's an honest answer and a strong one.

---

# PART 9 — RULES

- **Rules decide, the LLM assists.** Hierarchy, arithmetic, dates never touch a model.
- **`core/` imports nothing from `student/` or `administration/`.** One-way dependencies.
- **No FastAPI imports in any `service.py`.** Keeps logic testable without UI.
- **Every state change goes through `state_machine.py`.**
- **Seed ~200 historical proposals** or the analytics look empty.
- **Stuck 15 minutes? Hard-code it**, note it, move on.
- **Commit whenever something works.** Integrate at every checkpoint.

**Non-goals:** real auth · email/WhatsApp · OCR · Postgres · Docker · vector DB · parallel approvals · mobile · tests · IRIS API calls · calendar · assignments · anything off the demo path.

**Open:** team name, Team ID, PS ID, Theme, and whether PRAVAAH is the final name.

---

# PART 10 — WHAT YOU SAY ON STAGE

> We measured this before we built it. In a real university's approval logs — 81,000 events — the decision takes 1.8 days inside a 69-day process. Approvers hold 13% of the time.
>
> The time goes before anyone approves anything: students not starting paperwork they don't know how to begin, rejections that take 1.7 days to notice but 2.4 hours to fix, and one in ten requests that go quiet and are never chased by anyone.
>
> Every existing system digitises the approval. We built for the other 87%.
