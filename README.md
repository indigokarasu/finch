# Finch

<p align="center">
  <img src="./assets/readme/hero.jpg" width="100%" alt="Finch, a self-improvement skill for AI agents">
</p>

> Tell your agent something once. Finch finds your corrections, proposes them as rules with your own words as evidence, and keeps memory short enough to be read.

One skill for **Hermes**, **Claude Code**, **Claude Duet**, **Muse Code** and the **Muse app**. You get the same six results in each. How they are reached differs, because each platform has its own history, memory and scheduling.

## Quickstart

| Where | How |
|---|---|
| Claude Code, Claude Duet | `/plugin install finch --marketplace indigokarasu/finch` |
| Hermes | `hermes skills install indigokarasu/finch/skills/finch` |
| Muse Code | [Steps](skills/finch/platforms/muse-code.md#install) |
| Muse app | [Steps](skills/finch/platforms/muse-app.md#install) |

Then ask your agent to "run a finch review".

## What you get

1. **It sticks.** Correct something once, and later sessions follow it.
2. **It's yours.** Every rule rests on your own words, and you said yes to it.
3. **Memory stays usable.** It fits what the agent loads, and no rule is lost to make room.
4. **You see what's in flight** without keeping the list yourself.
5. **It runs without you,** and speaks up only when there is something to decide.
6. **It's honest.** If it couldn't read something, it says so.

| | Sticks | Yours | Memory usable | In flight | Runs alone | Honest |
|---|---|---|---|---|---|---|
| [Hermes](skills/finch/platforms/hermes.md) | yes | yes | yes | tracker page | yes | yes |
| [Claude Code](skills/finch/platforms/claude-code.md) | yes | yes | yes | tracker page | yes | yes |
| [Claude Duet](skills/finch/platforms/claude-duet.md) | yes | yes | yes | Tasks page | yes | yes |
| [Muse Code](skills/finch/platforms/muse-code.md) | yes | yes | yes | tracker page | yes, with cron | yes |
| [Muse app](skills/finch/platforms/muse-app.md) | yes | yes | yes | a page Muse keeps | yes | yes |

The table is the design. What has actually been run is in [evals/outcomes.md](evals/outcomes.md).

## What it doesn't do

It doesn't act on tasks, read your mail or calendar, or change other skills by itself.

## Development

```bash
python -m unittest discover -s tests -v
python scripts/check_no_pii.py     # must pass before any push
```

Start from the six results, not from the script. A platform gets its own guide in `skills/finch/platforms/` and uses what it already has. `finch.py` (Python 3.9+, standard library only) helps where a platform lacks something. This repo is public: tests use made-up data only.

*Part of the [OCAS Agent Suite](https://github.com/indigokarasu).*
