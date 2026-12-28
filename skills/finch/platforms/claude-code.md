# Finch in Claude Code

Claude Code already saves some corrections in its auto memory. Finch catches the ones it missed, checks them with the
user, and uses that same memory. The script only reads history and keeps the record; you save rules yourself.

| Result | How it is reached here |
|---|---|
| It sticks | your own auto memory, loaded at the start of every session |
| It is theirs | `propose` checks each quote; you save only what they accept |
| Memory stays usable | `memory check`, before and after you shorten the index |
| They see what is in flight | `track`, which writes `~/.finch/tracker.md` |
| It runs without them | a Claude Code scheduled task on this computer |
| It is honest | `collect` exits 3 when neither the hook nor the session files can be read |

Run the script as `python3 <skill folder>/scripts/finch.py`. Add `--platform claude-code` if `doctor` says otherwise.

## Review

1. `proposals --status all` lists what still waits for an answer and what they declined. `collect` prints new messages, from the plugin's hook and from Claude Code's session files.
2. Write a JSON list and run `propose --from FILE`. Each item has `kind` (`rule`, `skill` or `fact`), `text`, `quote`, `message` (its id), and `target` for a skill.
3. `done BATCH`, then `collect` again while `left_for_next_batch` is above 0.
4. Show the proposals. Record the answer with `decide ID accept` or `decline`.
5. Write the new `MEMORY.md` index to a scratch file first: one line per accepted rule, stating the rule. Test it with `memory check --memory-file <your MEMORY.md> --proposed FILE`. If it doesn't `fit`, shorten lines that aren't rules.
6. Save the index and one note per rule, of type `feedback`, in the memory folder you were given. A fact they agree to is a note of type `user`.

This memory covers one project. If a rule sounds general, ask once whether it should go in `~/.claude/CLAUDE.md` for every project.

## In flight

`track show`, then `track apply --from FILE` with only the changes:
`{"op":"set","list":"inflight","id":"x","set":{"title":"...","next_step":"..."}}` or
`{"op":"close","list":"todos","id":"y","evidence":"..."}`. `set` adds the item if it is new.
Lists are `projects`, `inflight` and `todos`. An in-flight `state` is `in_progress`, `blocked` or `waiting_on_NAME`.

## Install

`/plugin install finch --marketplace indigokarasu/finch` adds this skill and one hook. The hook saves each message the
user types to `~/.finch/captures.jsonl`, on their computer and readable only by them. Pasted blocks and anything shaped
like a password or key are left out, and messages go after 60 days.

For a schedule, create a task that runs only on this computer, since a cloud task can't see these files. Use the
prompts `schedule` prints, and only if the user asks.
