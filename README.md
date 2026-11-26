# Meeting-to-Action Tracker

Turns raw meeting notes into a clean action list (task, owner, due date, priority), saved as CSV and Markdown with a short summary by owner. Built to reduce the manual work of chasing actions after meetings.

## The problem it solves
Actions agreed in meetings get lost in notes and emails. This tool pulls them out, resolves relative dates ("by Friday", "next week", "before month end") against the meeting date, and flags overdue and unassigned items.

## Two modes
| Mode | Needs | Best for |
|---|---|---|
| `offline` | Nothing (Python only) | Structured notes with lines like `Action: Ananya to ... by Friday` |
| `claude` | `ANTHROPIC_API_KEY` and `pip install anthropic` | Free-form notes; the Claude API extracts actions into JSON |
| `auto` (default) | | Uses `claude` when a key is set, otherwise `offline` |

## Run it
```bash
python meeting_to_actions.py sample_notes/*.txt --out output --today 2026-11-26
# with Claude:
export ANTHROPIC_API_KEY=...
python meeting_to_actions.py sample_notes/*.txt --mode claude
```
A sample run is in [`sample_output/actions.md`](sample_output/actions.md).

## Example output
| Due | Owner | Task | Priority |
|---|---|---|---|
| 2026-11-21 | Rohan | Confirm the group flight fare and attendee manifest | High |
| 2026-11-27 | Ananya | Run the data-cleanse sprint and share a revised migration date | Medium |
| 2026-11-30 | Isha | Fix the reconciliation exceptions | High |

## Tests
`python -m pytest` runs 6 tests covering date resolution, owner and priority extraction, JSON parsing, and the Claude path using a fake client (no key or network needed).

## Notes
- Notes and names in `sample_notes/` are **fictional**.
- The Claude path has been unit-tested with a stand-in client but not run against the live API in this repository's sample run; set a key to use it.
- Built by Anubhav Saxena with Claude Code as a build assistant, as a practical example of AI adoption in operations work.
