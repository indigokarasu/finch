# Finch in Hermes

`scripts/finch.py` does the exact work here, because jobs run alone and Hermes's memory is one small shared file.
Run it as `python3 <skill folder>/scripts/finch.py`. Add `--platform hermes` if `doctor` doesn't say `hermes`.

| Result | How it is reached here |
|---|---|
| It sticks | `MEMORY.md`, which Hermes loads into every session |
| It is theirs | `propose` checks each quote against the message; `memory add` takes only accepted rules |
| Memory stays usable | `memory check`, `trim` and `apply` work within Hermes's limit and take its lock |
| They see what is in flight | `track`, which writes `tracker.md` |
| It runs without them | two Hermes jobs, printed by `schedule`. They need the terminal tool |
| It is honest | `collect` exits 3 when `state.db` can't be read |

## Review

1. `proposals --status all` lists what still waits for an answer and what they declined. `memory check` shows how much room there is. `collect` prints new messages from people. Prompts from jobs and webhooks are left out.
2. Write a JSON list and run `propose --from FILE`. Each item has `kind` (`rule`, `skill` or `fact`), `text`, `quote`, `message` (its id), and `target` for a skill.
3. `done BATCH`, then `collect` again while `left_for_next_batch` is above 0.
4. Show the proposals. After the answer: `decide ID accept` or `decline`, then `memory add --proposal ID` for a rule. A fact they agree to goes in with `memory add --text`. A skill fix they agree to is an edit to that skill, shown to them first.

## Memory

Never edit `MEMORY.md` directly.

- `memory check` shows size, limit, room left and `sha`.
- `memory trim` helps only when memory is over its limit. It shows what it would drop, and `--apply` drops it. An entry that holds a rule never goes.
- `memory apply --from FILE --base SHA` saves your shorter version: the whole new text, with a line holding only `§` between entries. Use it to make room. It refuses if a rule is missing or memory changed meanwhile.

## In flight

`track show`, then `track apply --from FILE` with only the changes:
`{"op":"set","list":"inflight","id":"x","set":{"title":"...","next_step":"..."}}` or
`{"op":"close","list":"todos","id":"y","evidence":"..."}`. `set` adds the item if it is new.
Lists are `projects`, `inflight` and `todos`. An in-flight `state` is `in_progress`, `blocked` or `waiting_on_NAME`.

## Install

`hermes skills install indigokarasu/finch/skills/finch`, then run `schedule` and create the jobs if the user asks.

## Moving from 3.x

- The skill is now `finch`. Remove `ocas-finch` once the new one works, so two skills don't answer.
- Replace the `finch:daily`, `finch:weekly` and `finch:track` jobs with the two that `schedule` prints.
- `tracker.json` is read where it was. The first change moves 3.x's extra notes to `tracker-3x-extra.json`.
- Gone: the scan and its ledger, server watchers, the mail reader, and edits to other skills without asking. They remain in the 3.4.0 tag.
