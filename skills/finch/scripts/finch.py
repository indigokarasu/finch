#!/usr/bin/env python3
"""finch.py: exact work for the platforms where Finch needs a script.

Finch is defined by the results the user gets (SKILL.md). Hermes, Claude Code
and Muse Code need help reading history and keeping a record, so this script
does that there, picking each one's history, limit and schedule. Claude Duet and
the Muse app do it all with their own tools; here the script only says so.
Standard library only, Python 3.9+.

  finch.py doctor                    what platform is this, and what can Finch do here
  finch.py capture                   (hook) save the user's message from stdin
  finch.py collect                   new user messages that no review has read yet
  finch.py done BATCH                mark a collected batch as reviewed
  finch.py propose --from FILE       store proposed rules; each needs a real quote
  finch.py proposals | decide ID accept|decline
  finch.py memory check              size, limit and lost rules, on any memory file
  finch.py memory add|trim|apply     Hermes only; elsewhere the agent saves its own memory
  finch.py track show|apply
  finch.py schedule                  print the jobs to create here (creates nothing)

Every command prints JSON. Exit codes: 0 done, 1 refused, 2 bad usage,
3 a source could not be read, so "nothing found" would be a guess.

Override detection with --platform NAME or FINCH_PLATFORM.
"""
import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    import fcntl
except ImportError:
    fcntl = None
try:
    import msvcrt
except ImportError:
    msvcrt = None

VERSION = "4.0.0"
DELIM = "\n§\n"  # how Hermes separates entries in MEMORY.md
DAY = 86400


class Refused(Exception):
    """A deliberate no. Printed as {"ok": false, "refused": ...}, exit 1."""


# ---------------------------------------------------------------- platforms

# One row per platform.
#   guide    the file that says how this platform reaches Finch's results
#   history  sources `collect` reads; None = the platform's own tools do the whole job
#   layout   entries = blocks split by a section sign; index = one line per memory
#   chars/bytes/lines  the most the platform loads; None = no such limit
INDEX = {"layout": "index", "chars": None, "bytes": 25000, "lines": 200}
PLATFORMS = {
    "hermes": {
        "title": "Hermes", "guide": "platforms/hermes.md", "history": ["hermes-db"],
        "layout": "entries", "chars": 2200, "bytes": None, "lines": None, "limit_from": "Hermes default",
        "schedule": "Run each command below. The job needs the terminal tool, or it cannot run this script.",
    },
    "claude-code": {
        "title": "Claude Code", "guide": "platforms/claude-code.md", "history": ["captures", "claude-transcripts"],
        **INDEX, "limit_from": "Claude Code docs",
        "schedule": "Create a scheduled task that runs only on this computer with each prompt below.",
    },
    "muse-code": {
        "title": "Muse Code", "guide": "platforms/muse-code.md", "history": ["captures"],
        **INDEX, "limit_from": "Finch's own; Muse Code documents no size limit",
        "schedule": "Add each command to this computer's crontab. Muse Code's own /loop stops after 7 days.",
    },
    "claude-duet": {
        "title": "Claude Duet or Claude Code on the web", "guide": "platforms/claude-duet.md", "history": None,
        **INDEX, "limit_from": "Claude Code docs", "schedule": None,
    },
    "muse-app": {
        "title": "Muse app", "guide": "platforms/muse-app.md", "history": None,
        "layout": "index", "chars": 40000, "bytes": None, "lines": None,
        "limit_from": "reported by Muse: it may rebuild a longer document", "schedule": None,
    },
    "unknown": {
        "title": "Unknown", "guide": "SKILL.md", "history": ["captures"],
        "layout": None, "chars": None, "bytes": None, "lines": None, "limit_from": "none", "schedule": None,
    },
}
ALIASES = {"duet": "claude-duet", "claude-web": "claude-duet", "claude": "claude-code", "muse": "muse-app"}


def canonical(name):
    name = ALIASES.get(name.strip().lower(), name.strip().lower())
    if name not in PLATFORMS:
        raise Refused("unknown platform name %r; use one of: %s" % (
            name, ", ".join(sorted(set(PLATFORMS) - {"unknown"}))))
    return name


def markers(env):
    """Platforms whose own session markers are present. Markers a shell profile
    could export for every program (HERMES_HOME) are weak and count last."""
    found = {}
    if env.get("CLAUDECODE") == "1":
        cloud = env.get("CLAUDE_CODE_REMOTE") == "true"
        found["claude-duet" if cloud else "claude-code"] = "CLAUDECODE" + (" and CLAUDE_CODE_REMOTE" if cloud else "")
    for key in ("HERMES_SESSION_ID", "HERMES_SESSION_KEY", "HERMES_CRON_SESSION"):
        if env.get(key):
            found["hermes"] = key
            break
    if env.get("MUSE_SESSION_ID"):
        found["muse-code"] = "MUSE_SESSION_ID"
    return found


def detect(env, explicit=None):
    """Return (platform, why). Two agents' markers at once means unknown: one
    agent can start another, and guessing would edit the wrong memory."""
    found = markers(env)
    for source, value in (("--platform", explicit), ("FINCH_PLATFORM", env.get("FINCH_PLATFORM"))):
        if value:
            name = canonical(value)
            why = "set by " + source
            others = sorted(set(found) - {name})
            if others and name not in found:
                why += ", although this session looks like " + " and ".join(others)
            return name, why
    if len(found) == 1:
        return next(iter(found.items()))
    if found:
        return "unknown", "markers for more than one agent: " + ", ".join(sorted(found))
    if env.get("HERMES_HOME"):
        return "hermes", "HERMES_HOME"
    return "unknown", "no agent left a marker in this environment"


class Context:
    def __init__(self, env, explicit=None, memory_file=None):
        self.env = env
        self.name, self.why = detect(env, explicit)
        self.spec = PLATFORMS[self.name]
        self.home = Path(env.get("HOME") or os.path.expanduser("~"))
        self.memory_override = Path(memory_file).expanduser() if memory_file else None
        self.state = self._state()

    def path(self, name):
        return self.state / name

    # -- where things live
    def hermes_home(self):
        base = Path(self.env.get("HERMES_HOME") or self.home / ".hermes").expanduser()
        profile = self.env.get("HERMES_PROFILE") or ""
        if profile and base.name != profile and (base / "profiles" / profile).is_dir():
            return base / "profiles" / profile
        return base

    def _state(self):
        if self.env.get("FINCH_HOME"):
            return Path(self.env["FINCH_HOME"]).expanduser()
        if self.name == "hermes":  # where 3.x kept its data, so the tracker carries over
            base = Path(self.env.get("HERMES_HOME") or self.home / ".hermes").expanduser()
            return base / "commons" / "data" / "ocas-finch"
        return self.home / ".finch"

    def claude_config(self):
        return Path(self.env.get("CLAUDE_CONFIG_DIR") or self.home / ".claude").expanduser()

    def memory_file(self):
        """The memory file, or None where the platform has none Finch can name."""
        if self.memory_override:
            return self.memory_override
        if self.name == "hermes":
            return self.hermes_home() / "memories" / "MEMORY.md"
        if self.name == "claude-code":
            if self.env.get("CLAUDE_CODE_DISABLE_AUTO_MEMORY") == "1":
                return None
            custom = _json_file(self.claude_config() / "settings.json", {}).get("autoMemoryDirectory")
            if custom:
                return Path(custom.replace("~", str(self.home), 1) if custom.startswith("~") else custom) / "MEMORY.md"
            name = self.env.get("CLAUDE_CODE_PROJECT_DIR_NAME") if self.env.get("CLAUDE_CONFIG_DIR") else None
            name = name or re.sub(r"[^A-Za-z0-9]", "-", str(project_root(self.env)))
            return self.claude_config() / "projects" / name / "memory" / "MEMORY.md"
        if self.name == "muse-code":
            return project_root(self.env) / ".agents" / "memory" / "MEMORY.md"
        return None

    def limits(self):
        out = {k: self.spec[k] for k in ("chars", "bytes", "lines")}
        source = self.spec["limit_from"]
        if self.name == "hermes":
            with contextlib.suppress(OSError):
                config = (self.hermes_home() / "config.yaml").read_text(encoding="utf-8")
                hit = re.search(r"^\s+memory_char_limit:\s*(\d+)", config, re.M)
                if hit:
                    out["chars"], source = int(hit.group(1)), "Hermes config.yaml"
        if self.env.get("FINCH_MEMORY_LIMIT", "").isdigit():
            unit = "chars" if self.spec["layout"] == "entries" else "bytes"
            out[unit], source = int(self.env["FINCH_MEMORY_LIMIT"]), "FINCH_MEMORY_LIMIT"
        return out, source

    def write_block(self):
        """Why this script won't write memory here, or None when it will."""
        if self.name == "unknown":
            return "Finch can't tell which agent this is. Pass --platform."
        if self.name != "hermes":
            return "%s saves its own memory. Save it with your own memory, as %s says." % (self.spec["title"], self.spec["guide"])
        path = self.memory_file()
        if not path.parent.is_dir():
            return "no memory folder at %s. Pass --memory-file with the path your platform gave you." % path.parent
        return None


def project_root(env):
    """The main repository folder, shared by its worktrees, or the current folder."""
    cwd = env.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        out = subprocess.run(["git", "-C", cwd, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                             capture_output=True, text=True, timeout=10)
        common = Path(out.stdout.strip()) if out.returncode == 0 else None
        if common and common.name == ".git":
            return common.parent
        if common:  # a submodule keeps its data elsewhere; use its own folder
            top = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=10)
            return Path(top.stdout.strip() or cwd)
    return Path(os.path.realpath(cwd))


# ---------------------------------------------------------------- files

def now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def _json_file(path, default):
    """Read JSON. A missing file is the default; a damaged one is an error,
    because treating it as empty would let the next write destroy it."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return default
    try:
        return json.loads(text)
    except ValueError as exc:
        raise Refused("%s is not valid JSON (%s); nothing was changed" % (path, exc))


def read_jsonl(path):
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    out = []
    for line in lines:
        with contextlib.suppress(ValueError):
            row = json.loads(line)
            if isinstance(row, dict):
                out.append(row)
    return out


def atomic_write(path, text, mode=0o600):
    """Whole file or nothing. Follows a symlink, keeps an existing file's mode."""
    path = Path(os.path.realpath(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        mode = path.stat().st_mode & 0o777
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def write_json(path, value):
    atomic_write(path, json.dumps(value, indent=1, ensure_ascii=False) + "\n")


def write_jsonl(path, rows):
    atomic_write(path, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


@contextlib.contextmanager
def locked(path, wait=10.0):
    """Hold <path>.lock the way Hermes's memory tool does: an exclusive lock on
    a sibling file that is never deleted. Waits, then refuses."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if fcntl is None and msvcrt is None:
        raise Refused("this system has no file locking Finch can use; nothing was written")
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(path.with_suffix(path.suffix + ".lock")), flags, 0o600)
    deadline = time.monotonic() + wait
    try:
        while True:
            try:
                if fcntl:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                else:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise Refused("%s is locked by another program; nothing was written" % path.name)
                time.sleep(0.05)
        try:
            yield
        finally:
            with contextlib.suppress(OSError):
                if fcntl:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                else:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    finally:
        os.close(fd)


# ---------------------------------------------------------------- the user's words

NOT_THE_USER = [  # text a program put inside the user's message
    re.compile(r"<pasted_content[^>]*>.*?</pasted_content[^>]*>", re.S),
    re.compile(r"<(system-reminder|local-command-[a-z]+|command-[a-z]+|task-notification)\b[^>]*>.*?</\1>", re.S),
]
SECRETS = [
    re.compile(r"\b(?:sk|pk)-[A-Za-z0-9_-]{20,}\b|\bgh[pousr]_[A-Za-z0-9]{30,}\b|\bxox[baprs]-[A-Za-z0-9-]{12,}\b"
               r"|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b|\bbearer\s+[A-Za-z0-9._-]{20,}", re.I),
    re.compile(r"(?i)\b(?:password|passcode|passphrase|api key|secret|token)(?:\s*[:=]\s*|\s+is\s+)(?=\S*\d)\S{6,}"),
]
# Hints order the reading and decide which messages get context. They never
# filter: every message goes to the review.
HINT = re.compile(
    r"\b(always|never|don'?t|do not|stop|must|instead|wrong|again|actually|prefer|remember|next time|from now on"
    r"|going forward|should(?:n'?t)? have|not what i|i (?:told|said|asked|meant)|no|why did(?:n'?t)? you|this way)\b", re.I)


def clean(text):
    for rx in NOT_THE_USER:
        text = rx.sub("[not the user's words]" if "pasted" in rx.pattern else "", text)
    for rx in SECRETS:
        text = rx.sub("[secret removed]", text)
    return text.strip()


def key_of(session, text):
    return hashlib.sha256(("%s\0%s" % (session, " ".join(text.split()))).encode("utf-8")).hexdigest()[:12]


def epoch(value):
    """Seconds since 1970 from a number or an ISO time; None when unreadable."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) / (1000 if value > 1e11 else 1)
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp()


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


JOB_START = "Use the finch skill on platform "  # Finch's own scheduled prompts are not the user talking


def message(platform, session, ts, text, before=""):
    text = clean(text)
    if not text or text == "[not the user's words]" or text.startswith(JOB_START):
        return None
    # The day is part of the id: a "No" said again next week is a new message.
    row = {"id": key_of("%s %s" % (session, iso(ts)[:10]), text), "ts": iso(ts), "platform": platform, "session": str(session), "text": text}
    if HINT.search(text):
        row["hint"] = True
        if before:
            row["before"] = clean(before)[-300:]
    return row


def twin(row):
    """The same for every copy of one message. A continued session can replay
    older messages under a new session id, with their old times."""
    return key_of(row["ts"], row["text"])


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def cmd_capture(ctx, args):
    """Hook entry point. It must never slow, block or talk into the chat, so
    every failure is recorded beside the data and the exit code stays 0."""
    try:
        event = json.loads(sys.stdin.read() or "{}")
        if ctx.spec["history"] is None or ctx.env.get("CLAUDE_CODE_ENTRYPOINT", "").startswith("sdk"):
            return None  # the platform keeps its own chats, or a program wrote the prompt
        text = event.get("prompt") or ""
        row = message(ctx.name, event.get("session_id") or "none", time.time(), str(text))
        if row:
            path = ctx.path("captures.jsonl")
            with locked(path, wait=2.0):
                rows = read_jsonl(path)
                if row["id"] not in {r.get("id") for r in rows[-200:]}:
                    fresh = [r for r in rows if (epoch(r.get("ts")) or 0) > time.time() - args.keep_days * DAY]
                    if len(fresh) < len(rows):
                        write_jsonl(path, fresh + [row])
                    else:
                        fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
                        with os.fdopen(fd, "a", encoding="utf-8") as f:
                            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception as exc:  # noqa: BLE001 - a hook may never fail the user's message
        with contextlib.suppress(Exception):
            write_json(ctx.path("capture-error.json"), {"at": iso(time.time()), "error": type(exc).__name__ + ": " + str(exc)})
    if ctx.name == "muse-code":
        print("{}")  # Muse Code hooks answer in JSON; Claude would read any text here as context
    return None


def from_captures(ctx, since):
    path = ctx.path("captures.jsonl")
    if not path.exists():
        return "missing", [], "no hook has saved a message yet"
    rows = [r for r in read_jsonl(path) if (epoch(r.get("ts")) or 0) >= since and r.get("text")]
    failed = _json_file(ctx.path("capture-error.json"), None)
    note = "last capture error %s: %s" % (failed["at"], failed["error"]) if failed else ""
    return ("ok" if rows else "quiet"), rows, note


def from_hermes_db(ctx, since):
    """Hermes keeps every session in state.db. Opened read-only."""
    path = ctx.hermes_home() / "state.db"
    if not path.exists():
        return "missing", [], "no state.db in %s" % path.parent
    rows, before, last = [], "", None
    db = sqlite3.connect("%s?mode=ro" % path.resolve().as_uri(), uri=True, timeout=10)
    try:
        cols = {r[1] for r in db.execute("PRAGMA table_info(messages)")}
        summary = "COALESCE(m._compressed_summary, 0)" if "_compressed_summary" in cols else "0"
        for session, role, content, ts, compacted in db.execute(
                "SELECT m.session_id, m.role, m.content, m.timestamp, %s FROM messages m "
                "JOIN sessions s ON s.id = m.session_id WHERE m.timestamp >= ? "
                "AND m.role IN ('user', 'assistant') AND COALESCE(s.source, '') NOT IN ('cron', 'webhook', 'subagent') "
                "ORDER BY m.session_id, m.id" % summary, (since,)):
            if session != last:
                before, last = "", session
            if role == "assistant":
                before = content or before
            elif not compacted and content:
                row = message("hermes", session, ts, content, before)
                rows += [row] if row else []
    finally:
        db.close()
    return ("ok" if rows else "quiet"), rows, ""


def from_claude_transcripts(ctx, since):
    """Claude Code's own session files. Anthropic calls the format internal, so
    this is a backstop for the hook and says so when it can't be read."""
    root = ctx.claude_config() / "projects"
    files = [p for p in root.glob("*/*.jsonl") if p.stat().st_mtime >= since] if root.is_dir() else []
    if not files:
        return "missing", [], "no session files from this period in %s" % root
    rows, seen = [], 0
    for path in files:
        before = ""
        for entry in read_jsonl(path):
            body = entry.get("message") if isinstance(entry.get("message"), dict) else {}
            if entry.get("type") == "assistant":
                before = text_of(body.get("content")) or before
            if entry.get("type") != "user" or "content" not in body:
                continue
            seen += 1
            origin = entry.get("origin")
            human = origin.get("kind") == "human" if isinstance(origin, dict) else origin is None
            ts = epoch(entry.get("timestamp"))
            if (entry.get("isMeta") or entry.get("isSidechain") or entry.get("isCompactSummary") or not human
                    or entry.get("promptSource") == "sdk" or ts is None or ts < since):
                continue
            row = message("claude-code", entry.get("sessionId") or path.stem, ts, text_of(body["content"]), before)
            rows += [row] if row else []
    if not seen:
        return "unreadable", [], "%d session files, none in a format Finch knows" % len(files)
    return ("ok" if rows else "quiet"), rows, "the format is internal to Claude Code and can change"


READERS = {"captures": from_captures, "hermes-db": from_hermes_db, "claude-transcripts": from_claude_transcripts}


def cmd_collect(ctx, args):
    since = time.time() - args.days * DAY
    sources, merged = [], {}
    for name in args.source or ctx.spec["history"]:
        try:
            status, rows, note = READERS[name](ctx, since)
        except (OSError, ValueError, KeyError, AttributeError, sqlite3.Error) as exc:
            status, rows, note = "unreadable", [], "%s: %s" % (type(exc).__name__, exc)
        sources.append({"source": name, "status": status, "messages": len(rows), **({"note": note} if note else {})})
        for r in rows:  # the same message can come from the hook and from history; keep the one with context
            if r["id"] not in merged or ("before" in r and "before" not in merged[r["id"]]):
                merged[r["id"]] = r
    reviewed = _json_file(ctx.path("reviewed.json"), {})
    once = {}
    for r in merged.values():
        if r["id"] not in reviewed and twin(r) not in reviewed:
            once.setdefault(twin(r), r)
    fresh = sorted(once.values(), key=lambda r: r["ts"])
    batch, size = [], 0
    for r in fresh:
        size += len(r["text"]) + len(r.get("before", ""))
        if batch and size > args.max_chars:
            break
        batch.append(r)
    answered = [s for s in sources if s["status"] in ("ok", "quiet")]
    broken = [s for s in sources if s["status"] == "unreadable"]
    out = {"ok": True, "platform": ctx.name, "days": args.days, "sources": sources,
           "messages": batch, "left_for_next_batch": len(fresh) - len(batch)}
    if batch or (answered and not broken):
        write_json(ctx.path("last-review.json"), {"at": iso(time.time())})
    if batch:
        out["batch"] = "b" + hashlib.sha256("".join(r["id"] for r in batch).encode()).hexdigest()[:8]
        write_json(ctx.path("batch.json"), {"batch": out["batch"], "messages": batch})
    elif broken or not answered:
        out.update(ok=False, gap="No source answered, so this is not 'nothing to learn'. Tell the user which one failed.")
    else:
        out["quiet"] = "Every new message has been reviewed."
    return out


def cmd_done(ctx, args):
    batch = _json_file(ctx.path("batch.json"), {})
    if batch.get("batch") != args.batch:
        raise Refused("batch %s is not the last one collected (%s)" % (args.batch, batch.get("batch")))
    path = ctx.path("reviewed.json")
    with locked(path):
        seen = {k: t for k, t in _json_file(path, {}).items() if t > time.time() - 120 * DAY}
        seen.update({k: int(time.time()) for m in batch["messages"] for k in (m["id"], twin(m))})
        write_json(path, seen)
    return {"ok": True, "reviewed": len(batch["messages"])}


# ---------------------------------------------------------------- proposals

KINDS = {
    "rule": "how the agent should work, for memory",
    "skill": "a fix to one skill, named in target",
    "fact": "something about the user, for their own memory store, not a rule",
}


def same(text):
    return re.sub(r"\W+", " ", text.lower()).strip()


def cmd_propose(ctx, args):
    raw = sys.stdin.read() if args.from_file == "-" else Path(args.from_file).read_text(encoding="utf-8")
    items = json.loads(raw)
    words = {m["id"]: m for m in _json_file(ctx.path("batch.json"), {}).get("messages", [])}
    path = ctx.path("proposals.jsonl")
    added, rejected = [], []
    with locked(path):
        rows = read_jsonl(path)
        known = {same(r["text"]): r for r in rows}
        number = max([int(r["id"][1:]) for r in rows] or [0])
        for item in items if isinstance(items, list) else [items]:
            text = " ".join(str(item.get("text") or "").split())
            source = words.get(item.get("message"))
            quote = " ".join(str(item.get("quote") or "").split())
            old = known.get(same(text))
            reason = None
            if not text or len(text) > 300:
                reason = "text must be 1 to 300 characters"
            elif item.get("kind") not in KINDS:
                reason = "kind must be one of " + ", ".join(KINDS)
            elif item["kind"] == "skill" and not item.get("target"):
                reason = "a skill fix needs target"
            elif source is None:
                reason = "message id is not in the last collected batch"
            elif len(quote) < 3 or quote not in " ".join(source["text"].split()):
                reason = "the quote is not in that message; quote the user word for word"
            elif any(rx.search(text) for rx in SECRETS):
                reason = "looks like it holds a secret"
            elif old and not (old["status"] == "declined" and (epoch(source["ts"]) or 0) > (epoch(old.get("decided")) or 0)):
                reason = "already %s as %s" % (old["status"], old["id"])
            if reason:
                rejected.append({"text": text[:80], "why": reason})
                continue
            number += 1
            row = {"id": "P%d" % number, "status": "open", "kind": item["kind"], "text": text, "quote": quote,
                   "said": source["ts"], "platform": source["platform"], "target": item.get("target"),
                   "proposed": iso(time.time())}
            if old:  # they said it again after a no: ask once more, and show both
                row["said_no_before"] = {"id": old["id"], "on": old.get("decided")}
            rows.append(row)
            known[same(text)] = row
            added.append(row)
        if added:
            write_jsonl(path, rows)
    return {"ok": not rejected or bool(added), "added": added, "rejected": rejected}


def cmd_proposals(ctx, args):
    rows = read_jsonl(ctx.path("proposals.jsonl"))
    return {"ok": True, "proposals": [r for r in rows if args.status in ("all", r["status"])]}


def cmd_decide(ctx, args):
    path = ctx.path("proposals.jsonl")
    with locked(path):
        rows = read_jsonl(path)
        row = next((r for r in rows if r["id"].lower() == args.id.lower()), None)
        if row is None:
            raise Refused("no proposal %s" % args.id)
        if row["status"] == "applied":
            raise Refused("%s is already in memory" % row["id"])
        row.update(status={"accept": "accepted", "decline": "declined"}[args.answer], decided=iso(time.time()))
        write_jsonl(path, rows)
    out = {"ok": True, "proposal": row}
    if row["status"] == "accepted":
        block = ctx.write_block()
        out["next"] = {
            "rule": block or "memory add --proposal %s" % row["id"],
            "skill": "Show the user the change to %s and make it only on their yes." % row.get("target"),
            "fact": "Save it in the user's own memory store, not as a rule.",
        }[row["kind"]]
    return out


# ---------------------------------------------------------------- memory

RULE = re.compile(r"\b(always|never|must|do not|don'?t)\b", re.I)
LOW = re.compile(r"\b(nice to know|optionally|might|maybe|sometimes|fyi)\b|\bsee\b.*(references?/|SKILL\.md)", re.I)


def layout_of(text):
    """What the text itself looks like, or None when it could be either."""
    if DELIM in text:
        return "entries"
    if re.search(r"^\s*[-*] .*\]\([^)]+\.md\)", text, re.M) or re.match(r"(---\n|# )", text):
        return "index"
    return None


def split(text, layout):
    return [e for e in (p.strip() for p in text.split(DELIM if layout == "entries" else "\n")) if e]


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def over(text, limits):
    size = {"chars": len(text), "bytes": len(text.encode("utf-8")), "lines": len(text.splitlines())}
    return size, ["%s %d > %d" % (k, size[k], limits[k]) for k in size if limits[k] and size[k] > limits[k]]


class Memory:
    """A platform's memory file. In Hermes this is the only code that changes it."""

    def __init__(self, ctx, write):
        if write and ctx.write_block():
            raise Refused(ctx.write_block())
        self.ctx, self.path, self.layout = ctx, ctx.memory_file(), ctx.spec["layout"]
        self.limits, self.limit_from = ctx.limits()
        if self.path is None:
            raise Refused("no memory file here that Finch can name. Pass --memory-file.")

    def read(self):
        try:
            with open(self.path, encoding="utf-8", newline="") as f:
                text = f.read()
        except FileNotFoundError:
            return ""
        except UnicodeDecodeError:
            raise Refused("%s is not UTF-8 text; nothing was changed" % self.path.name)
        found = layout_of(text)
        if self.layout and found and found != self.layout:
            raise Refused("%s is laid out like %s, not %s. Check --platform; nothing was changed." % (
                self.path, "a Hermes memory" if found == "entries" else "a Claude or Muse index", self.ctx.spec["title"]))
        return text

    def replace(self, old, new, removed, reason):
        """Archive what goes, back up, write, read back. The caller holds the lock."""
        size, problems = over(new, self.limits)
        if problems and size["chars"] >= len(old):
            raise Refused("that would leave memory over its limit (%s); nothing was changed" % ", ".join(problems))
        if self.read() != old:
            raise Refused("memory changed while Finch was working; run it again")
        stamp = now().strftime("%Y%m%dT%H%M%SZ")
        if old:
            backups = self.ctx.path("backups")
            atomic_write(backups / ("MEMORY.md.%s.%s" % (stamp, sha(old))), old)
            for stale in sorted(backups.glob("MEMORY.md.*"))[:-10]:
                stale.unlink()
        if removed:
            archive = self.ctx.path("memory-archive.jsonl")
            with open(archive, "a", encoding="utf-8") as f:
                for entry in removed:
                    f.write(json.dumps({"at": stamp, "file": str(self.path), "why": reason, "entry": entry},
                                       ensure_ascii=False) + "\n")
        atomic_write(self.path, new)
        if self.read() != new:
            raise Refused("the file did not read back as written; the backup is in %s" % self.ctx.path("backups"))
        return {"ok": True, "changed": True, "size": size, "limits": self.limits, "removed": removed,
                "still_over": problems, "sha": sha(new)}


def accepted_rules(ctx):
    return [same(r["text"]) for r in read_jsonl(ctx.path("proposals.jsonl"))
            if r.get("kind") == "rule" and r.get("status") in ("accepted", "applied")]


def holds_rule(entry, accepted):
    """A rule by its wording, or because the user accepted it as one."""
    return bool(RULE.search(entry)) or any(a and a in same(entry) for a in accepted)


def missing_rules(old, new, layout, accepted=()):
    """Rule sentences of the old text that the new one lacks. By sentence, so a
    long entry can be shortened around the rule it holds."""
    kept = " ".join(new.split())
    parts = [p.strip() for e in split(old, layout) for line in e.splitlines() for p in re.split(r"(?<=[.!?])\s+", line)]
    lost = [p for p in parts if RULE.search(p) and " ".join(p.split()) not in kept]
    whole_old, whole_new = same(old), same(new)
    return lost + [a for a in accepted if a in whole_old and a not in whole_new and a not in {same(p) for p in lost}]


def cmd_memory_check(ctx, args):
    mem = Memory(ctx, write=False)
    text = mem.read()
    size, problems = over(text, mem.limits)
    entries = split(text, mem.layout or layout_of(text) or "index")
    out = {"ok": True, "platform": ctx.name, "file": str(mem.path), "exists": mem.path.exists(), "layout": mem.layout,
           "size": size, "limits": mem.limits, "limit_from": mem.limit_from, "over_limit": problems,
           "room": {k: mem.limits[k] - size[k] for k in size if mem.limits[k]}, "sha": sha(text),
           "entries": len(entries), "rules": sum(holds_rule(e, accepted_rules(ctx)) for e in entries), "can_write": not ctx.write_block()}
    if args.proposed:
        new = Path(args.proposed).read_text(encoding="utf-8")
        _, bad = over(new, mem.limits)
        lost = missing_rules(text, new, mem.layout or "index", accepted_rules(ctx))
        out["proposed"] = {"over_limit": bad, "rules_lost": lost, "fits": not bad and not lost}
    return out


def cmd_memory_add(ctx, args):
    proposals, row = ctx.path("proposals.jsonl"), None
    if args.proposal:
        row = next((r for r in read_jsonl(proposals) if r["id"].lower() == args.proposal.lower()), None)
        if not row or row["status"] != "accepted" or row["kind"] != "rule":
            raise Refused("%s is not an accepted rule; the user has to accept it first" % args.proposal)
    text = " ".join((row["text"] if row else args.text).split())
    if not text or any(rx.search(text) for rx in SECRETS):
        raise Refused("the entry is empty or looks like it holds a secret; nothing was written")
    mem = Memory(ctx, write=True)
    with locked(mem.path):
        old = mem.read()
        if same(text) in {same(e) for e in split(old, mem.layout)}:
            out = {"ok": True, "changed": False, "why": "already there"}
        else:
            out = mem.replace(old, old.rstrip() + DELIM + text if old.strip() else text, [], "add")
    if row:
        with locked(proposals):
            rows = read_jsonl(proposals)
            next(r for r in rows if r["id"] == row["id"]).update(status="applied", applied=iso(time.time()))
            write_jsonl(proposals, rows)
    return out


def cmd_memory_trim(ctx, args):
    """Remove the least useful whole entries until memory fits. Rules never go.
    If that can't work, nothing is removed."""
    mem = Memory(ctx, write=True)
    with locked(mem.path) if args.apply else contextlib.nullcontext():
        old = mem.read()
        entries = split(old, mem.layout)
        if not over(old, mem.limits)[1]:
            return {"ok": True, "changed": False, "why": "already within its limit"}
        accepted = accepted_rules(ctx)
        order = sorted((i for i, e in enumerate(entries) if not holds_rule(e, accepted)),
                       key=lambda i: (not LOW.search(entries[i]), -i))
        gone = []
        while over(DELIM.join(e for i, e in enumerate(entries) if i not in gone), mem.limits)[1]:
            if not order:
                raise Refused("the rules alone are over the limit; nothing was removed. "
                              "Merge some rules with the user, then use 'memory apply'.")
            gone.append(order.pop(0))
        new = DELIM.join(e for i, e in enumerate(entries) if i not in gone)
        removed = [entries[i] for i in sorted(gone)]
        if not args.apply:
            return {"ok": True, "changed": False, "would_remove": removed, "size_after": over(new, mem.limits)[0]}
        return mem.replace(old, new, removed, "trim")


def cmd_memory_apply(ctx, args):
    """Replace memory with a version the model wrote, if it is safe."""
    mem = Memory(ctx, write=True)
    new = Path(args.from_file).read_text(encoding="utf-8")
    with locked(mem.path):
        old = mem.read()
        if sha(old) != args.base:
            raise Refused("memory changed since you read it (now %s). Read it again first." % sha(old))
        if new == old:
            return {"ok": True, "changed": False, "why": "no difference"}
        found = layout_of(new)
        if found and found != mem.layout:
            raise Refused("the new text is laid out for another platform")
        if old.strip() and not new.strip():
            raise Refused("the new text is empty")
        lost = [e for e in missing_rules(old, new, mem.layout, accepted_rules(ctx)) if same(e) not in {same(d) for d in args.drop_rule}]
        if lost:
            raise Refused("these rules would be lost: %s. Keep them, or name each with --drop-rule "
                          "after the user agrees." % json.dumps(lost, ensure_ascii=False))
        kept = set(split(new, mem.layout))
        return mem.replace(old, new, [e for e in split(old, mem.layout) if e not in kept], "apply")


# ---------------------------------------------------------------- tracker

FIELDS = {
    "projects": {"name", "summary", "owner", "last_activity", "evidence"},
    "inflight": {"title", "project", "owner", "state", "started", "last_seen", "next_step", "evidence"},
    "todos": {"text", "project", "owner", "status", "added", "evidence"},
}
CLOSED = {"done", "dropped"}


def load_tracker(ctx):
    t = _json_file(ctx.path("tracker.json"), {k: [] for k in FIELDS})
    if not isinstance(t, dict) or not all(isinstance(t.get(k), list) for k in FIELDS):
        raise Refused("%s is not a tracker; nothing was changed" % ctx.path("tracker.json"))
    return t


def is_closed(row):
    return (row.get("state") or row.get("status")) in CLOSED


def brief(row):
    out = {}
    for k, v in row.items():
        if k != "evidence" and v not in (None, "", []):
            out[k] = v if not isinstance(v, str) or len(v) <= 160 else v[:157] + "..."
    return out


def review_age(ctx):
    """The daily job reads this, so a weekly review that stopped gets noticed."""
    last = _json_file(ctx.path("last-review.json"), {}).get("at")
    late = bool(last) and time.time() - (epoch(last) or 0) > 8 * DAY
    return {"last_review": last, **({"review_overdue": "No review since %s. Tell the user, and check its job." % last[:10]} if late else {})}


def cmd_track_show(ctx, args):
    t = load_tracker(ctx)
    return {"ok": True, **review_age(ctx), **{k: [r if args.full else brief(r) for r in t[k] if args.full or not is_closed(r)] for k in FIELDS}}


def cmd_track_apply(ctx, args):
    """Apply small changes, so the model never rewrites the whole record."""
    raw = sys.stdin.read() if args.from_file == "-" else Path(args.from_file).read_text(encoding="utf-8")
    ops = json.loads(raw)
    if not ops:
        return {"ok": True, "applied": 0}
    path, today = ctx.path("tracker.json"), now().date().isoformat()
    with locked(path):
        t = load_tracker(ctx)
        extra = {k: t.pop(k) for k in list(t) if k not in FIELDS}
        for n, op in enumerate(ops if isinstance(ops, list) else [ops], 1):
            table, ident, values = op.get("list"), str(op.get("id") or ""), op.get("set") or {}
            if table not in FIELDS or not ident or op.get("op") not in ("set", "close"):
                raise Refused("change %d needs op (set or close), list and id; nothing was changed" % n)
            row = next((r for r in t[table] if r.get("id") == ident), None)
            if op["op"] == "close":
                if row is None or table == "projects":
                    raise Refused("change %d: no open item %s in %s; nothing was changed" % (n, ident, table))
                if not op.get("evidence"):
                    raise Refused("change %d: closing %s needs evidence; nothing was changed" % (n, ident))
                row.update({"state" if table == "inflight" else "status": op.get("as", "done"),
                            "evidence": str(op["evidence"]), "closed": today})
                continue
            unknown = set(values) - FIELDS[table]
            if unknown or (values.get("state") or values.get("status")) in CLOSED:
                raise Refused("change %d: %s; nothing was changed" % (
                    n, "unknown fields " + ", ".join(sorted(unknown)) if unknown else "use close, with evidence"))
            state = values.get("state", "in_progress")
            if table == "inflight" and state not in ("in_progress", "blocked", "stalled") and not state.startswith("waiting_on_"):
                raise Refused("change %d: state must be in_progress, blocked, stalled or waiting_on_NAME; nothing was changed" % n)
            if row is None:
                row = {"id": ident, **({"started": today, "state": "in_progress"} if table == "inflight" else
                                       {"added": today, "status": "open"} if table == "todos" else {})}
                t[table].append(row)
            row.update(values)
            if table == "inflight" and "last_seen" not in values:
                row["last_seen"] = today
        week = (now() - timedelta(days=7)).date().isoformat()
        month = (now() - timedelta(days=30)).date().isoformat()
        for r in t["inflight"]:
            if r.get("state") == "in_progress" and str(r.get("last_seen") or today)[:10] < week:
                r["state"] = "stalled"
        old = [{"list": k, **r} for k in ("inflight", "todos") for r in t[k]
               if is_closed(r) and str(r.get("closed") or r.get("last_seen") or today)[:10] < month]
        if old:
            gone = {(r["list"], r.get("id")) for r in old}
            write_jsonl(ctx.path("tracker-closed.jsonl"), read_jsonl(ctx.path("tracker-closed.jsonl")) + old)
            for k in ("inflight", "todos"):
                t[k] = [r for r in t[k] if (k, r.get("id")) not in gone]
        if extra:  # 3.x let notes grow inside the record
            write_json(ctx.path("tracker-3x-extra.json"), extra)
        write_json(path, t)
        atomic_write(ctx.path("tracker.md"), render(t))
    return {"ok": True, "applied": n, "open": {k: sum(not is_closed(r) for r in t[k]) for k in FIELDS},
            "page": str(ctx.path("tracker.md"))}


def render(t):
    out = ["# In flight", ""]
    live = [r for r in t["inflight"] if not is_closed(r)]

    def section(title, rows, line):
        if rows:
            out.extend(["## " + title, ""] + [line(r) for r in rows] + [""])

    def item(r):
        where = ", ".join(x for x in (r.get("project"), "last " + str(r.get("last_seen") or "?")[:10]) if x)
        return "- %s (%s)%s" % (r.get("title") or r.get("id"), where, ": " + r["next_step"] if r.get("next_step") else "")

    waiting = [r for r in live if str(r.get("state")).startswith("waiting_on_")]
    section("Waiting", waiting, lambda r: item(r) + " [%s]" % r["state"][len("waiting_on_"):])
    section("In progress", [r for r in live if r.get("state") == "in_progress"], item)
    section("Blocked or stalled", [r for r in live if r not in waiting and r.get("state") != "in_progress"], item)
    section("Todos", [r for r in t["todos"] if not is_closed(r)], lambda r: "- %s" % (r.get("text") or r.get("title") or r.get("id")))
    week = (now() - timedelta(days=7)).date().isoformat()
    section("Closed this week", [r for r in t["inflight"] + t["todos"] if is_closed(r) and str(r.get("closed") or "") >= week],
            lambda r: "- %s: %s" % (r.get("title") or r.get("text") or r.get("id"), r.get("evidence")))
    section("Projects", t["projects"], lambda r: "- **%s**%s" % (
        r.get("name") or r.get("id"), ": " + r["summary"] if r.get("summary") else ""))
    return "\n".join(out).rstrip() + "\n"


# ---------------------------------------------------------------- schedule, doctor

JOBS = [
    ("finch-review", "0 7 * * 1", JOB_START + "{platform}. Do the review: collect new messages, propose "
     "rules with exact quotes, mark the batch done, and show me the numbered proposals. Write nothing to memory. "
     "If collect reports a gap, say which source failed instead of saying there was nothing. "
     "If there is nothing to decide and no gap, say nothing."),
    ("finch-track", "0 6 * * *", JOB_START + "{platform}. Do the tracker update: read 'track show', "
     "find what moved since yesterday, and send only the changes to 'track apply'. Close an item only with evidence. "
     "Act on nothing. Say nothing if nothing changed, unless 'track show' says the review is overdue."),
]


def cmd_schedule(ctx, args):
    out = {"ok": bool(ctx.spec["schedule"]), "platform": ctx.name, "how": ctx.spec["schedule"] or "Pass --platform.", "jobs": []}
    for name, cron, prompt in JOBS:
        job = {"name": name, "cron": cron, "prompt": prompt.format(platform=ctx.name)}
        if ctx.name == "hermes":
            job["command"] = 'hermes cron create "%s" "%s" --name %s --skill finch' % (cron, job["prompt"], name)
        elif ctx.name == "muse-code":
            job["command"] = "%s cd %s && %s exec --disable-approval %s >> %s 2>&1" % (
                cron, shlex.quote(os.getcwd()), shlex.quote(shutil.which("muse") or "muse"),
                shlex.quote(job["prompt"]), shlex.quote(str(ctx.path("jobs.log"))))
        out["jobs"].append(job)
    return out


def cmd_doctor(ctx, args):
    out = {"ok": ctx.name != "unknown", "finch": VERSION, "platform": ctx.name, "title": ctx.spec["title"],
           "because": ctx.why, "read_next": ctx.spec["guide"]}
    if ctx.spec["history"] is None:
        out["note"] = "No script needed here. Use this platform's own tools, as the guide says."
        return out
    path, limits, block = ctx.memory_file(), ctx.limits(), ctx.write_block()
    out.update(history=ctx.spec["history"], state_folder=str(ctx.state), memory={
        "file": str(path) if path else None, "layout": ctx.spec["layout"], "limits": limits[0], "limit_from": limits[1],
        "written_by": "this script" if not block else "nobody yet" if ctx.name in ("hermes", "unknown") else "the agent",
        **({"note": block} if block else {})})
    return out


# ---------------------------------------------------------------- command line

def parser():
    ap = argparse.ArgumentParser(prog="finch.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=VERSION)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--platform", help="override detection: " + ", ".join(sorted(set(PLATFORMS) - {"unknown"})))
    sub = ap.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def add(where, name, func, text, memory=False):
        p = where.add_parser(name, parents=[common], help=text, description=text)
        p.set_defaults(func=func, memory_file=None)
        if memory:
            p.add_argument("--memory-file", help="use this memory file instead of the platform's own")
        return p

    add(sub, "doctor", cmd_doctor, "Show the platform and what Finch can do here.", memory=True)
    p = add(sub, "capture", cmd_capture, "Hook: save the user's message from stdin. Prints no text.")
    p.add_argument("--keep-days", type=int, default=60)
    p = add(sub, "collect", cmd_collect, "Print new user messages that no review has read.")
    p.add_argument("--days", type=float, default=14)
    p.add_argument("--max-chars", type=int, default=40000)
    p.add_argument("--source", action="append", choices=sorted(READERS), help="read this source instead of the default")
    add(sub, "done", cmd_done, "Mark a batch reviewed.").add_argument("batch")
    add(sub, "propose", cmd_propose, "Store proposals: a JSON list of {kind, text, quote, message, target}."
        ).add_argument("--from", dest="from_file", required=True, metavar="FILE")
    add(sub, "proposals", cmd_proposals, "List proposals.").add_argument(
        "--status", default="open", choices=["open", "accepted", "declined", "applied", "all"])
    p = add(sub, "decide", cmd_decide, "Record the user's answer to a proposal.")
    p.add_argument("id")
    p.add_argument("answer", choices=["accept", "decline"])

    memory = sub.add_parser("memory", help="Check or change the memory file.").add_subparsers(dest="action", required=True)
    add(memory, "check", cmd_memory_check, "Size, limit, layout and sha. Changes nothing.", True).add_argument(
        "--proposed", metavar="FILE", help="also test a new version")
    group = add(memory, "add", cmd_memory_add, "Hermes: add one entry.", True).add_mutually_exclusive_group(required=True)
    group.add_argument("--text")
    group.add_argument("--proposal", metavar="ID")
    add(memory, "trim", cmd_memory_trim, "Hermes: drop the least useful entries until it fits. A dry run without --apply.", True
        ).add_argument("--apply", action="store_true")
    p = add(memory, "apply", cmd_memory_apply, "Hermes: replace memory with a new version, if no rule is lost.", True)
    p.add_argument("--from", dest="from_file", required=True, metavar="FILE")
    p.add_argument("--base", required=True, metavar="SHA", help="the sha 'memory check' printed")
    p.add_argument("--drop-rule", action="append", default=[], metavar="TEXT")

    track = sub.add_parser("track", help="Projects, tasks and todos in flight.").add_subparsers(dest="action", required=True)
    add(track, "show", cmd_track_show, "Open items, shortened.").add_argument("--full", action="store_true")
    add(track, "apply", cmd_track_apply, "Apply changes: a JSON list of {op, list, id, set, evidence}."
        ).add_argument("--from", dest="from_file", required=True, metavar="FILE")
    add(sub, "schedule", cmd_schedule, "Print the jobs to create here. Creates nothing.")
    return ap


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        ctx = Context(os.environ, args.platform, args.memory_file)
        if ctx.spec["history"] is None and args.func not in (cmd_doctor, cmd_capture, cmd_memory_check):
            raise Refused("%s does this with its own tools. Read %s." % (ctx.spec["title"], ctx.spec["guide"]))
        out = args.func(ctx, args)
    except Refused as exc:
        if args.command == "capture":
            return 0
        out = {"ok": False, "refused": str(exc)}
    except (OSError, ValueError, KeyError, AttributeError, TypeError) as exc:
        out = {"ok": False, "refused": "%s: %s" % (type(exc).__name__, exc)}
    if out is None:
        return 0
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0 if out.get("ok") else 3 if out.get("gap") else 1


if __name__ == "__main__":
    sys.exit(main())
