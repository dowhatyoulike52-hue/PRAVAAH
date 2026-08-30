"""Heuristic free-text → structured-field extraction, used only in MOCK_MODE.

This is a stand-in for what the real LLM does naturally: read one plain-
language description and pull out title/venue/date/budget/etc. It's regex
+ fuzzy date parsing, not NLP — good enough for a demo, not a substitute
for the real model. With ANTHROPIC_API_KEY set, generate_proposal() skips
this entirely and lets the actual LLM read the free text.

Note: literal keywords use inline (?i:...) scoped case-insensitivity —
a plain re.I flag would make [A-Z] match lowercase too, which breaks the
"only capture actual proper nouns" logic in the name-capturing groups.
"""
import re
from datetime import datetime

from dateutil import parser as dateparser

MONEY_RE = re.compile(r"(?i:₹|rs\.?|inr)\s?([\d,]+(?:\.\d+)?)")
BUDGET_RE = re.compile(r"(?i:budget)\s*(?i:is|of|:)?\s*(?i:₹|rs\.?|inr)?\s*([\d,]+(?:\.\d+)?)")
ATTENDANCE_RE = re.compile(r"(\d+)\s*(?i:people|students|attendees|participants|guests|folks)\b")
TIME_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s?(?i:(am|pm))\b")
DAYS_RE = re.compile(r"(\d+)\s*(?i:day)")
SPONSOR_RE = re.compile(
    r"(?i:sponsor(?:ed)?)\s*(?i:by)?\s*([A-Z][\w&.\-]*(?:\s+[A-Z][\w&.\-]*)*)"
    r"\s*(?i:for)\s*(?i:₹|rs\.?|inr)?\s*([\d,]+)"
)
VENUE_RE = re.compile(r"\bat\s+(?:the\s+)?([A-Z][\w&'\-]*(?:\s+[A-Z][\w&'\-]*){0,4})")
COORDINATOR_RE = re.compile(r"(?i:coordinator)(?:\s*(?i:is|:))?\s*((?:Dr\.|Prof\.|Mr\.|Ms\.)?\s?[A-Z][a-z]+(?:\s[A-Z][a-z]+)?)")
DEPT_RE = re.compile(r"(?i:department|dept\.?)\s*(?i:of)?\s*([A-Z][A-Za-z&]+(?:\s[A-Z][A-Za-z&]+)*)")
DEPT_SUFFIX_RE = re.compile(r"([A-Z][A-Za-z&]+(?:\s[A-Z][A-Za-z&]+)*)\s+(?i:department)")
ROOM_RE = re.compile(r"\b(?i:room|block)\s*[:#\-]?\s*([A-Za-z0-9\-]{1,20})")
BATCH_RE = re.compile(
    r"(?i:\b(20\d{2})\s*batch\b|\bbatch\s+of\s+(20\d{2})\b|"
    r"\b([1-4](?:st|nd|rd|th)\s*year)\b|\b([1-8](?:st|nd|rd|th)\s*sem(?:ester)?)\b)"
)
COURSE_SUBJECT_RE = re.compile(r"(?i:\bthe\s+([a-z]+)\s+(?:faculty|professor|teacher|instructor|course|class)\b)")
FACULTY_NAME_RE = re.compile(
    r"(?i:\b(?:professor|faculty|teacher|instructor)\s+(?:is\s+)?"
    r"((?:Dr\.|Prof\.|Mr\.|Ms\.)\s?[A-Z][a-z]+(?:\s[A-Z][a-z]+)?))"
)
LEADER_RE = re.compile(r"^([A-Z][\w&'\-]*(?:\s+[A-Z][\w&'\-]*){0,3})\s+(?i:wants?|would like|is planning|plans?|needs?)")
PRONOUNS = {"i", "we", "you", "he", "she", "they", "it"}
EXTERNAL_KEYWORDS = ("external", "outside guest", "guest speaker", "visiting", "chief guest")
HIGH_SEVERITY_KEYWORDS = (
    "urgent", "serious", "severe", "emergency", "unsafe", "danger", "leak", "fire",
    # Hostel complaints specifically: conduct/safety violations, not just
    # physical hazards — a roommate smoking or being reported for something
    # is exactly the kind of thing that needs to reach Dean, Student Welfare
    # rather than stopping at routine hostel administration.
    "smoking", "smoke", "alcohol", "drinking", "drugs", "harass", "assault",
    "threat", "misconduct", "molest", "abuse", "violat", "unhygienic",
    "unsanitary", "infest",
)

MONTHS = r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
DATE_CANDIDATE_RE = re.compile(
    rf"\b\d{{4}}-\d{{2}}-\d{{2}}\b"
    rf"|\b\d{{1,2}}/\d{{1,2}}/\d{{2,4}}\b"
    rf"|\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{MONTHS})[a-z]*\.?,?\s*\d{{4}}\b"
    rf"|\b(?:{MONTHS})[a-z]*\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s*\d{{4}}\b",
    re.I,
)


def _times(text: str) -> list[str]:
    out = []
    for h, m, ap in TIME_RE.findall(text):
        h = int(h)
        m = int(m) if m else 0
        if ap.lower() == "pm" and h != 12:
            h += 12
        if ap.lower() == "am" and h == 12:
            h = 0
        out.append(f"{h:02d}:{m:02d}")
    return out


def _date(text: str) -> str | None:
    match = DATE_CANDIDATE_RE.search(text)
    if not match:
        return None
    try:
        dt = dateparser.parse(match.group(0), fuzzy=True, default=datetime(2026, 1, 1))
        return dt.date().isoformat()
    except (ValueError, OverflowError, TypeError):
        return None


def extract(text: str) -> dict:
    """Best-effort structured fields pulled from one free-text description."""
    text = text or ""

    sponsor_match = SPONSOR_RE.search(text)
    sponsor_name = sponsor_match.group(1).strip() if sponsor_match else None
    sponsor_amount = float(sponsor_match.group(2).replace(",", "")) if sponsor_match else 0

    budget_match = BUDGET_RE.search(text)
    if budget_match:
        budget_total = float(budget_match.group(1).replace(",", ""))
    else:
        money = [float(m.replace(",", "")) for m in MONEY_RE.findall(text)]
        if sponsor_amount and sponsor_amount in money:
            money.remove(sponsor_amount)
        budget_total = money[0] if money else 0

    attendance_match = ATTENDANCE_RE.search(text)
    attendance = int(attendance_match.group(1)) if attendance_match else 0

    times = _times(text)
    start_time = times[0] if len(times) >= 1 else None
    end_time = times[1] if len(times) >= 2 else None

    venue_match = VENUE_RE.search(text)
    venue = venue_match.group(1).strip() if venue_match else None

    coordinator_match = COORDINATOR_RE.search(text)
    faculty_coordinator = coordinator_match.group(1).strip() if coordinator_match else None

    dept_match = DEPT_RE.search(text) or DEPT_SUFFIX_RE.search(text)
    faculty_department = dept_match.group(1).strip() if dept_match else None

    leader_match = LEADER_RE.search(text.strip())
    leader = leader_match.group(1).strip() if leader_match else None
    if leader and leader.lower() in PRONOUNS:
        leader = None

    days_match = DAYS_RE.search(text)
    days = int(days_match.group(1)) if days_match else None

    room_match = ROOM_RE.search(text)
    room = room_match.group(1).strip() if room_match else None

    batch_match = BATCH_RE.search(text)
    batch = next((g for g in batch_match.groups() if g), None) if batch_match else None

    course_match = COURSE_SUBJECT_RE.search(text)
    course = course_match.group(1).strip().title() if course_match else None

    faculty_name_match = FACULTY_NAME_RE.search(text)
    current_faculty = faculty_name_match.group(1).strip() if faculty_name_match else None

    return {
        "leader": leader,
        "venue": venue,
        "event_date": _date(text),
        "start_time": start_time,
        "end_time": end_time,
        "budget_total": budget_total,
        "attendance": attendance,
        "sponsor_name": sponsor_name,
        "sponsor_amount": sponsor_amount,
        "faculty_coordinator": faculty_coordinator,
        "faculty_department": faculty_department,
        "external_guests": any(k in text.lower() for k in EXTERNAL_KEYWORDS),
        "days": days,
        "room": room,
        "severity": "high" if any(k in text.lower() for k in HIGH_SEVERITY_KEYWORDS) else "low",
        "batch": batch,
        "course": course,
        "current_faculty": current_faculty,
    }
