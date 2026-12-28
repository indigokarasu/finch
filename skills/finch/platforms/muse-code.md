# Finch in Muse Code

Muse Code keeps project memory as an index and one note per topic. Use that memory. The script reads the user's messages
from a hook and keeps the record.

| Result | How it is reached here |
|---|---|
| It sticks | project memory in `.agents/memory/`: a note, and one line in its `MEMORY.md` |
| It is theirs | `propose` checks each quote; you save only what they accept |
| Memory stays usable | `memory check`. Muse Code gives no size limit, so Finch uses 200 lines or 25 KB |
| They see what is in flight | `track`, which writes `~/.finch/tracker.md` |
| It runs without them | this computer's cron runs `muse exec` |
| It is honest | `collect` exits 3 when the hook has saved nothing |

Follow the review and in-flight steps in `claude-code.md`, with `--platform muse-code` on every command and this memory folder.
Project memory is part of the repository, so save nothing there that others shouldn't read.

## Schedule

Only if the user asks: run `schedule` from the project folder and add the commands it prints to their crontab. Muse Code's own `/loop` also
takes a cron time, but it stops after 7 days, so it can't hold a weekly review.

A cron run writes to a log, not to the user. So add one line to the project's `MEMORY.md`: "Finch: at the start of a session,
run `proposals` and `track show`. Ask about open proposals, and say if the review is overdue."

## Install

Copy or link `skills/finch` into `~/.agents/skills/finch`. Then add the hook to `~/.config/muse/settings.json`:

```json
{
  "schema_version": 1,
  "hooks": {
    "UserPromptSubmit": [
      { "hooks": [ { "type": "command",
        "command": "python3 ~/.agents/skills/finch/scripts/finch.py capture --platform muse-code" } ] }
    ]
  }
}
```
