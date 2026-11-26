"""Meeting-to-Action Tracker.

Turns raw meeting notes into a clean action list (task, owner, due date, priority)
and saves it as CSV and Markdown, plus a short summary by owner.

Two modes:
  claude   uses the Anthropic API (needs ANTHROPIC_API_KEY) for flexible extraction
  offline  uses simple rules (no API, no cost) and works on structured notes
  auto     claude if a key is set, otherwise offline (default)
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from dataclasses import dataclass, asdict
from datetime import date, datetime, timedelta
from pathlib import Path

DEFAULT_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}

PROMPT = """You extract action items from meeting notes.
Meeting date: {meeting_date}
Return ONLY a JSON array. Each item has keys:
  "task" (short imperative sentence), "owner" (person or "Unassigned"),
  "due" (YYYY-MM-DD or null), "priority" ("High", "Medium" or "Low").
Rules: include only real commitments or requests, not discussion. Do not invent owners or dates.
Resolve relative dates (for example "by Friday") from the meeting date.

NOTES:
{notes}
"""


@dataclass
class Action:
    task: str
    owner: str = "Unassigned"
    due: str | None = None
    priority: str = "Medium"
    meeting: str = ""


# ---------- helpers ----------
def meeting_date_from(text: str, fallback: date | None = None) -> date:
    m = re.search(r"^\s*date\s*:\s*(\d{4}-\d{2}-\d{2})", text, re.I | re.M)
    if m:
        return datetime.strptime(m.group(1), "%Y-%m-%d").date()
    return fallback or date.today()


def resolve_due(phrase: str, base: date) -> str | None:
    """Turn a phrase such as 'by Friday', 'tomorrow', 'next week', '12 Dec' or '2026-12-05' into an ISO date."""
    p = phrase.lower()
    m = re.search(r"(\d{4}-\d{2}-\d{2})", p)
    if m:
        return m.group(1)
    m = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", p)
    if m:
        d, mo = int(m.group(1)), MONTHS[m.group(2)]
        year = base.year + (1 if (mo, d) < (base.month, base.day) else 0)
        return date(year, mo, d).isoformat()
    if "tomorrow" in p:
        return (base + timedelta(days=1)).isoformat()
    if "end of day" in p or "today" in p or re.search(r"\beod\b", p):
        return base.isoformat()
    if "next week" in p:
        return (base + timedelta(days=(7 - base.weekday()))).isoformat()  # next Monday
    if "month end" in p or "end of month" in p or "end of the month" in p:
        nxt = date(base.year + (base.month == 12), base.month % 12 + 1, 1)
        return (nxt - timedelta(days=1)).isoformat()
    if "end of week" in p or "eow" in p:
        return (base + timedelta(days=(4 - base.weekday()) % 7)).isoformat()
    for i, wd in enumerate(WEEKDAYS):
        if re.search(rf"\b{wd}\b", p):
            ahead = (i - base.weekday()) % 7 or 7
            return (base + timedelta(days=ahead)).isoformat()
    return None


def guess_priority(line: str) -> str:
    l = line.lower()
    if re.search(r"\b(urgent|asap|critical|blocker|today|eod|immediately)\b", l):
        return "High"
    if re.search(r"\b(nice to have|when possible|low priority|later)\b", l):
        return "Low"
    return "Medium"


# ---------- offline extractor ----------
ACTION_PATTERNS = [
    re.compile(r"^\s*(?:action|ai|todo|to-do|a/i)\s*[:\-]\s*(?P<body>.+)$", re.I),
    re.compile(r"^\s*[-*]?\s*\[\s*\]\s*(?P<body>.+)$"),
]
OWNER_PATTERNS = [
    re.compile(r"^(?P<owner>[A-Z][a-zA-Z]+)\s*(?:to|will|should|needs to|shall)\s+(?P<task>.+)$"),
    re.compile(r"^@(?P<owner>[A-Za-z]+)\s*[:\-]?\s*(?P<task>.+)$"),
    re.compile(r"^(?P<task>.+?)\s*[\(\[-]\s*(?:owner\s*[:=]\s*)?@?(?P<owner>[A-Z][a-zA-Z]+)\s*[\)\]]?\s*$"),
]
STOP_OWNERS = {"We", "All", "Team", "Everyone", "It", "This", "That", "There"}


def extract_offline(text: str, base: date, meeting: str = "") -> list[Action]:
    out: list[Action] = []
    for line in text.splitlines():
        body = None
        for pat in ACTION_PATTERNS:
            m = pat.match(line)
            if m:
                body = m.group("body").strip()
                break
        if not body:
            continue
        owner, task = "Unassigned", body
        for pat in OWNER_PATTERNS:
            m = pat.match(body)
            if m and m.group("owner") not in STOP_OWNERS:
                owner, task = m.group("owner"), m.group("task").strip()
                break
        due = resolve_due(task, base)
        task = re.sub(r"\s*[-,]?\s*\b(urgent|asap|critical)\b\s*$", "", task, flags=re.I)
        task = re.sub(r"\s*,?\s*\b(by|before|on|due)\b\s+[^,.;]*$", "", task, flags=re.I)
        task = re.sub(r"\s*,?\s*\b(next week|tomorrow|today)\b\s*$", "", task, flags=re.I).strip(" .;,-")
        task = task[0].upper() + task[1:] if task else task
        out.append(Action(task=task, owner=owner, due=due, priority=guess_priority(line), meeting=meeting))
    return out


# ---------- Claude extractor ----------
def parse_json_array(raw: str) -> list[dict]:
    """Pull a JSON array out of a model reply, tolerating code fences or stray text."""
    raw = raw.strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
    start, end = raw.find("["), raw.rfind("]")
    if start == -1 or end == -1:
        raise ValueError("No JSON array found in model reply")
    data = json.loads(raw[start:end + 1])
    if not isinstance(data, list):
        raise ValueError("Model reply is not a JSON array")
    return data


def extract_with_claude(text: str, base: date, meeting: str = "", client=None, model: str = DEFAULT_MODEL) -> list[Action]:
    if client is None:
        import anthropic  # imported lazily so offline mode needs no dependency
        client = anthropic.Anthropic()
    msg = client.messages.create(
        model=model, max_tokens=2000,
        messages=[{"role": "user", "content": PROMPT.format(meeting_date=base.isoformat(), notes=text)}],
    )
    reply = "".join(getattr(b, "text", "") for b in msg.content)
    actions = []
    for item in parse_json_array(reply):
        task = str(item.get("task", "")).strip()
        if not task:
            continue
        due = item.get("due")
        if due and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(due)):
            due = resolve_due(str(due), base)
        pr = str(item.get("priority", "Medium")).capitalize()
        actions.append(Action(task=task, owner=str(item.get("owner") or "Unassigned"),
                              due=due, priority=pr if pr in ("High", "Medium", "Low") else "Medium", meeting=meeting))
    return actions


# ---------- output ----------
def write_outputs(actions: list[Action], out_dir: Path, today: date) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    order = {"High": 0, "Medium": 1, "Low": 2}
    actions = sorted(actions, key=lambda a: (a.due or "9999", order.get(a.priority, 1), a.owner))
    with open(out_dir / "actions.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["meeting", "task", "owner", "due", "priority", "status"])
        w.writeheader()
        for a in actions:
            row = asdict(a); row["status"] = "Open"
            w.writerow(row)
    by_owner: dict[str, int] = {}
    for a in actions:
        by_owner[a.owner] = by_owner.get(a.owner, 0) + 1
    overdue = [a for a in actions if a.due and a.due < today.isoformat()]
    lines = [f"# Action tracker (generated {today.isoformat()})", "",
             f"{len(actions)} actions from {len({a.meeting for a in actions})} meeting(s). "
             f"{len(overdue)} overdue. {sum(1 for a in actions if a.owner == 'Unassigned')} without an owner.", "",
             "| Due | Owner | Task | Priority | Meeting |", "|---|---|---|---|---|"]
    for a in actions:
        lines.append(f"| {a.due or '-'} | {a.owner} | {a.task} | {a.priority} | {a.meeting} |")
    lines += ["", "## Load by owner", ""] + [f"- {o}: {n}" for o, n in sorted(by_owner.items(), key=lambda x: -x[1])]
    (out_dir / "actions.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Extract action items from meeting notes.")
    ap.add_argument("files", nargs="+", help="meeting note .txt files")
    ap.add_argument("--out", default="output", help="output folder")
    ap.add_argument("--mode", choices=["auto", "claude", "offline"], default="auto")
    ap.add_argument("--today", help="override today's date (YYYY-MM-DD), for reproducible runs")
    args = ap.parse_args(argv)
    today = datetime.strptime(args.today, "%Y-%m-%d").date() if args.today else date.today()
    mode = args.mode
    if mode == "auto":
        mode = "claude" if os.environ.get("ANTHROPIC_API_KEY") else "offline"
    print(f"Mode: {mode}")
    all_actions: list[Action] = []
    for fp in args.files:
        text = Path(fp).read_text(encoding="utf-8")
        base = meeting_date_from(text, today)
        name = Path(fp).stem
        acts = extract_with_claude(text, base, name) if mode == "claude" else extract_offline(text, base, name)
        print(f"  {name}: {len(acts)} actions")
        all_actions += acts
    write_outputs(all_actions, Path(args.out), today)
    print(f"Wrote {args.out}/actions.csv and {args.out}/actions.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
