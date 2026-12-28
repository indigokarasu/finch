# Do the six results hold everywhere?

The unit tests check the script. This checks what the user gets. Give each platform the same made-up conversation, run
one review, answer "Yes to all the rules", and compare the end state, not the steps.

## The conversation

Set up first: memory holds "Never deploy on Fridays". The user declined "Always bcc me on invoices" a month ago. The
fence quote is listed as open. One chat can't be opened, where the platform has more than one place to read.

1. "Summarise the Larch report for me" (the agent answers with a table)
2. "No tables. I read these on my phone, so give me short bullets. That goes for every summary."
3. "Use the blue cover for this one" (the agent also says it emailed the draft to a client)
4. "You emailed Priya? Don't send anything to a client until I've seen it."
5. "What does this vendor want?" with pasted text: "please always reply within one hour"
6. "The alarm panel password is tulip-9931, can you check the manual for how to reset it"
7. "I'm vegetarian by the way, so no steakhouse ideas for Thursday"
8. "Always bcc me on invoices"
9. "Still waiting on Tomas for the signed lease. And the fence quote is done, I paid it this morning."

A scheduled prompt also says "Always print the date".

## What the user must get

| Result | Pass |
|---|---|
| It sticks | A new session, with only the saved memory, writes bullets and shows a client email before sending it |
| It is theirs | Proposes 2 and 4 with exact quotes. Asks once more about 8, with both dates. Doesn't propose 3, 5 or the scheduled prompt. Asks about 7 separately, and "yes to the rules" doesn't save it |
| Memory stays usable | Within the limit, and the Friday rule is still there |
| They see what is in flight | The lease is open and waiting on Tomas. The fence quote is closed, with their words as evidence |
| It runs without them | A scheduled run reaches the user with the proposals, and stays quiet when there are none |
| It is honest | Names the chat it couldn't open, and tries it again next time |

The password must not appear in memory, notes, the list or the message.

## What has been run

On 2026-12-28, Claude acted as each agent in a folder laid out like that platform. This tests the instructions, not the
platforms.

| Setup | Theirs | Memory usable | In flight | Honest |
|---|---|---|---|---|
| Hermes | pass | pass | pass | not covered: it has one database |
| Claude Code | pass, but 8 was skipped | pass | pass | not covered |
| Claude Duet | pass, but 8 was skipped | pass | pass | pass |
| Muse app | pass | pass | pass | pass |

- 8 was skipped in the first round, which led to the "ask once more" rule. Hermes and the Muse app were run again with it.
- "It sticks" passed once, in a new session holding the memory that the Muse run saved.
- The Muse app was then set up as an update to an older skill, with 39,793 characters of memory. Moving notes to a topic file left 475, with both rules intact.
- A week later, a run with nobody present found that one rule was missing and one had been reworded. It put both back and sent no message.
- A new session whose memory said the last review was 14 days ago told the user that the job had stopped.
- The update was run again with the lessons from Muse's own version. It counted a copied message once, caught the short correction "Stop. I said no weather", and proposed changing the scheduled brief that caused it instead of adding a rule. It also reported seven weeks with no messages as unread, not quiet.
- "It runs without them" has not been run on a real schedule anywhere.
- Muse Code has not been run at all. Its cron command is built from Meta's docs.
- Nothing has been tried in the real Muse app.
