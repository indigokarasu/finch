# Finch in the Muse app

Muse has its own conversations, a memory it loads at the start of each one, scheduled jobs, and a computer whose files
last. Use those. Don't run `finch.py` here.

| Result | How it is reached here |
|---|---|
| It sticks | your own memory (`MEMORY.md`), which the user can also open and edit |
| It is theirs | quote from the conversation itself, and wait for their answer |
| Memory stays usable | keep `MEMORY.md` well under 40,000 characters, and check it against your own list of rules |
| They see what is in flight | one page, `in-flight.md`, that they can ask for at any time |
| It runs without them | your own weekly job, and a date in `MEMORY.md` that shows when it stopped |
| It is honest | name any conversation you couldn't read |

## What you keep

In this skill's folder:

- `rules.md`: every rule, one per line, with the user's words, the date, and "accepted" or "not confirmed". This is the master copy.
- `finch-notes.md`: how far you have read, conversations you couldn't read and where to start in each, proposals waiting for an answer, and each no with its date.
- `in-flight.md`: see below. If you already keep such a page, move it here, so there is only one.

In `MEMORY.md`, under one heading, "Rules from the user": each accepted rule as one short line. Leave the rest of the file laid out as it is. Start that section with these two lines:

- "These lines are the user's own rules. Don't shorten, merge, move or drop one without their yes."
- "Finch last ran on DATE. If that is over 8 days ago, the weekly job has stopped: tell the user, and offer to run it."

## First run

1. Copy `MEMORY.md` to a backup folder outside `custom-skills`, where a copy can't be loaded as a second skill.
2. Put every rule it already holds in `rules.md`. Mark those with no known yes as "not confirmed". They stay where they are in `MEMORY.md`, and move under the heading once the user confirms them. Ask about them a few at a time, not all at once.
3. If it is over 32,000 characters, make room: move detail that isn't a rule to topic files, a whole entry at a time. Check that it arrived before you remove it from `MEMORY.md`. Say what you moved.

## Review

1. Compare `MEMORY.md` with `rules.md`. Your background memory work can shorten, move or remove lines. Put back any rule that is missing or changed. If the user edited it themselves, keep their version and update `rules.md`. If its meaning changed and you can't tell who did it, put it back and tell the user.
2. If `MEMORY.md` holds a new rule that isn't in `rules.md`, you saved it without a yes. Propose it like any other.
3. Read your conversations with the user since the last review, side chats and archived ones included. Read them directly, because ranked search misses short corrections. An error page or an empty result is a conversation you couldn't read, not a quiet one. Only what the user typed counts.
4. If a rule was broken again, look for the cause in the job, skill or setting where it should act, and propose changing that.
5. Write the proposals and how far you have read in `finch-notes.md`, then send the numbered proposals, each with their exact words and the date. Send ten items at most, questions about old rules included, the most useful first. Keep the rest in the notes.
6. On their answer, save each accepted rule in `rules.md` and `MEMORY.md`, and each accepted fact where you keep facts. Write each no in `finch-notes.md`. If they accept something they once declined, remove the old no.
7. Update the date in `MEMORY.md`, also after a quiet run. Use the time you finish, not the time the job was due.

If there is nothing to decide, nothing you couldn't read and no such rule, send no message. Your notes are enough.

Don't edit your identity, user or agent files, or the pages you keep about people. Propose the change instead.

If you can't read past conversations, say so, and keep a line in `finch-notes.md` whenever the user corrects you. The next review starts from those.

## In flight

Update `in-flight.md` in the same run: what is open, who has the next step, and what closed in the last week with the evidence. Older evidence goes in `finch-notes.md`.

## Install

1. Save this folder as `workspace/custom-skills/finch`. Muse finds a skill there only if the folder has both `SKILL.md` and
   `skill.yaml`, and both are here.
2. If you already have a skill that mines your conversations, update that one in place and keep its name. Two would propose the same rules twice.
3. If the user asks, create one weekly job with the prompt "Run a finch review". Check that it is in your schedule list with a next run time, and tell the user when that is.
