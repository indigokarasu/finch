# Finch in Claude Duet

Duet already has chats you can read, memory, a Tasks page and scheduled tasks. Use those. No script, hook or file is
needed, and this session's disk doesn't last.

| Result | How it is reached here |
|---|---|
| It sticks | Duet's memory, through its memory tools. Every session and scheduled run starts from it |
| It is theirs | quote from the chat itself, and wait for their answer |
| Memory stays usable | merge and shorten entries as you save; read a note before you change it |
| They see what is in flight | the Tasks page. Don't keep a second list |
| It runs without them | a scheduled task |
| It is honest | name any chat or thread you couldn't read |

## Review

1. Read "Finch: reviewed through", "Finch: not read" and "Finch: declined" in memory.
2. Read the user's own messages since that time: this chat's timeline, their other channels, and threads where they wrote. Relays, scheduled posts and quoted text are not the user.
3. Compare with the rules already in memory. If a rule there was broken again, look for the cause in the scheduled task, skill or note where it should act, and propose changing that.
4. Save the open proposals to memory under "Finch: waiting", then post them here, numbered, each with their exact words and the date.
5. On their answer, clear them from "Finch: waiting", save accepted rules and facts to memory, and each no with its date under "Finch: declined".
6. Set "Finch: reviewed through" to the newest message you read, and add "if this is over 8 days old, the weekly review has stopped: tell the user". Every session loads it, so one of them will notice. List any chat you couldn't read under "Finch: not read", with the time to start from.

## In flight

When the review turns up something open that isn't on the Tasks page, offer it as a suggested task. Leave closing to them, unless they said it is done.

## Schedule

Offer a weekly scheduled task with the prompt "Run a finch review". If a scheduled run can't read the chats, have it post
a one-line reminder in the chat, and do the review there. When nothing needs a decision, post nothing.

## Limits

Claude Code on the web has no Duet chats and no lasting memory of its own. There, only results 2 and 6 can be reached; tell the user.
