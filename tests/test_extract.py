from datetime import date
from types import SimpleNamespace

import meeting_to_actions as m

BASE = date(2026, 11, 20)  # a Friday


def test_resolve_due_phrases():
    assert m.resolve_due("by tomorrow", BASE) == "2026-11-21"
    assert m.resolve_due("by Wednesday", BASE) == "2026-11-25"
    assert m.resolve_due("on 27 Nov", BASE) == "2026-11-27"
    assert m.resolve_due("before 4 Dec", BASE) == "2026-12-04"
    assert m.resolve_due("next week", BASE) == "2026-11-23"
    assert m.resolve_due("before month end", BASE) == "2026-11-30"
    assert m.resolve_due("by 2026-12-05", BASE) == "2026-12-05"
    assert m.resolve_due("no date here", BASE) is None


def test_offline_extracts_owner_task_due_priority():
    text = "Action: Rohan will confirm the flight fare by tomorrow - urgent\nrandom discussion line"
    [a] = m.extract_offline(text, BASE, "t")
    assert (a.owner, a.task, a.due, a.priority) == ("Rohan", "Confirm the flight fare", "2026-11-21", "High")


def test_unassigned_and_low_priority():
    [a] = m.extract_offline("Action: Review the SOP drafts when possible", BASE)
    assert a.owner == "Unassigned" and a.priority == "Low" and a.due is None


def test_meeting_date_parsed_from_notes():
    assert m.meeting_date_from("Title\nDate: 2026-11-24\n") == date(2026, 11, 24)


def test_parse_json_array_handles_code_fences():
    raw = 'Here you go:\n```json\n[{"task": "A", "owner": "X"}]\n```'
    assert m.parse_json_array(raw) == [{"task": "A", "owner": "X"}]


class FakeClient:
    """Stands in for anthropic.Anthropic so the Claude path is tested without a key or network."""

    def __init__(self, reply):
        self.messages = SimpleNamespace(create=lambda **kw: SimpleNamespace(content=[SimpleNamespace(text=reply)]))


def test_claude_path_normalises_output():
    reply = '[{"task": "Send deck", "owner": "Neha", "due": "Friday", "priority": "urgent"}, {"task": ""}]'
    acts = m.extract_with_claude("notes", BASE, "t", client=FakeClient(reply))
    assert len(acts) == 1
    assert acts[0].due == "2026-11-27" and acts[0].priority == "Medium" and acts[0].owner == "Neha"
