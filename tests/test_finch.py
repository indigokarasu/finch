#!/usr/bin/env python3
"""End-to-end tests of finch.py: every platform, the wrong platform and no platform.
Whether an agent reaches Finch's six results is tested by evals/outcomes.md instead.

Each test runs the script as a real process in an empty home folder with made-up
data. Nothing reads the developer's own files."""
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "skills" / "finch" / "scripts" / "finch.py"
sys.path.insert(0, str(SCRIPT.parent))
import finch  # noqa: E402

try:
    import fcntl
except ImportError:
    fcntl = None

MARKERS = {
    "hermes": {"HERMES_SESSION_ID": "s1"},
    "claude-code": {"CLAUDECODE": "1"},
    "claude-duet": {"CLAUDECODE": "1", "CLAUDE_CODE_REMOTE": "true"},
    "muse-code": {"MUSE_SESSION_ID": "s1"},
    "muse-app": {"FINCH_PLATFORM": "muse-app"},
    "unknown": {},
}
NATIVE = ("claude-duet", "muse-app")  # these need no script
INDEX = "# Memory\n- [Style](style.md): short answers\n- Never deploy on Fridays\n"
ENTRIES = finch.DELIM.join(["Never deploy on Fridays", "The demo server is blue", "FYI the logo changed"])


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(os.path.realpath(tmp.name))
        self.work = self.home / "work"
        self.work.mkdir()

    def env(self, platform, **more):
        base = {"HOME": str(self.home), "PATH": os.environ["PATH"], "PYTHONIOENCODING": "utf-8"}
        return {**base, **MARKERS[platform], **more}

    def run_raw(self, platform, *args, stdin="", **env):
        return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], input=stdin, text=True, encoding="utf-8",
                              capture_output=True, cwd=self.work, env=self.env(platform, **env), timeout=60)

    def finch(self, platform, *args, code=0, stdin="", **env):
        p = self.run_raw(platform, *args, stdin=stdin, **env)
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        self.assertEqual(p.stderr, "")
        return json.loads(p.stdout)

    def file(self, name, value):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")
        return path

    def memory(self, platform, text):
        where = {"hermes": ".hermes/memories/MEMORY.md", "muse-code": "work/.agents/memory/MEMORY.md",
                 "claude-code": ".claude/projects/%s/memory/MEMORY.md" % "".join(
                     c if c.isalnum() else "-" for c in str(self.work))}[platform]
        return self.file(where, text)

    def say(self, platform, text, session="s1"):
        return self.run_raw(platform, "capture", stdin=json.dumps(
            {"hook_event_name": "UserPromptSubmit", "session_id": session, "prompt": text}))

class Detection(Case):
    def test_each_platform_is_recognised_by_its_own_marker(self):
        for name in ("hermes", "claude-code", "claude-duet", "muse-code", "muse-app"):
            with self.subTest(name):
                self.assertEqual(self.finch(name, "doctor")["platform"], name)

    def test_no_marker_is_unknown(self):
        out = self.finch("unknown", "doctor", code=1)
        self.assertEqual(out["platform"], "unknown")
        self.assertEqual(out["memory"]["written_by"], "nobody yet")

    def test_two_agents_at_once_is_unknown_until_named(self):
        both = MARKERS["hermes"]
        self.assertEqual(self.finch("claude-code", "doctor", code=1, **both)["platform"], "unknown")
        self.assertEqual(self.finch("claude-code", "doctor", "--platform", "claude-code", **both)["platform"], "claude-code")

    def test_an_exported_hermes_home_does_not_hide_claude(self):
        self.assertEqual(self.finch("claude-code", "doctor", HERMES_HOME="/x")["platform"], "claude-code")
        self.assertEqual(self.finch("unknown", "doctor", HERMES_HOME="/x")["platform"], "hermes")

    def test_override_wins_says_so_and_takes_aliases(self):
        out = self.finch("claude-code", "doctor", "--platform", "muse-app")
        self.assertEqual(out["platform"], "muse-app")
        self.assertIn("looks like claude-code", out["because"])
        self.assertEqual(self.finch("unknown", "doctor", "--platform", "duet")["platform"], "claude-duet")
        self.assertIn("unknown platform name", self.finch("unknown", "doctor", "--platform", "emacs", code=1)["refused"])

    def test_every_platform_has_a_guide_and_a_complete_row(self):
        keys = set(finch.PLATFORMS["hermes"])
        for name, row in finch.PLATFORMS.items():
            self.assertEqual(keys, set(row), name)
            self.assertTrue((REPO / "skills/finch" / row["guide"]).is_file(), name)
            self.assertEqual(self.finch(name, "doctor", code=1 if name == "unknown" else 0)["read_next"], row["guide"])

    def test_platforms_that_need_no_script_are_sent_to_their_guide(self):
        for name in NATIVE:
            for args in (["collect"], ["schedule"], ["proposals"], ["track", "show"], ["memory", "add", "--text", "x y"]):
                with self.subTest(name + " " + args[0]):
                    self.assertIn("own tools", self.finch(name, *args, code=1)["refused"])
        self.assertFalse((self.home / ".finch").exists())

    def test_schedule(self):
        for name in ("hermes", "claude-code", "muse-code"):
            jobs = self.finch(name, "schedule")["jobs"]
            self.assertEqual(len(jobs), 2)
            self.assertEqual("command" in jobs[0], name != "claude-code")
        self.assertIn("exec --disable-approval 'Use the finch skill", self.finch("muse-code", "schedule")["jobs"][0]["command"])

    def test_the_muse_skill_file_matches_the_skill(self):
        skill = (REPO / "skills/finch/SKILL.md").read_text(encoding="utf-8")
        muse = (REPO / "skills/finch/skill.yaml").read_text(encoding="utf-8")
        for key in ("name", "description"):
            value = skill.split("\n%s: " % key, 1)[1].split("\n", 1)[0]
            self.assertIn('%s: "%s"' % (key, value), muse)

    def test_a_review_that_stopped_is_noticed(self):
        self.assertIsNone(self.finch("claude-code", "track", "show")["last_review"])
        self.say("claude-code", "hello there")
        self.finch("claude-code", "collect")
        self.assertNotIn("review_overdue", self.finch("claude-code", "track", "show"))
        self.file(".finch/last-review.json", '{"at": "2001-01-01T00:00:00Z"}')
        self.assertIn("2001-01-01", self.finch("claude-code", "track", "show")["review_overdue"])

    def test_limits(self):
        self.assertEqual(self.finch("hermes", "doctor")["memory"]["limits"]["chars"], 2200)
        self.file(".hermes/config.yaml", "memory:\n  memory_char_limit: 3000\n")
        self.assertEqual(self.finch("hermes", "doctor")["memory"]["limits"]["chars"], 3000)
        self.assertEqual(self.finch("claude-code", "doctor")["memory"]["limits"], {"chars": None, "bytes": 25000, "lines": 200})

    def test_claude_memory_paths(self):
        path = self.memory("claude-code", INDEX)
        self.assertEqual(self.finch("claude-code", "doctor")["memory"]["file"], str(path))
        self.assertIsNone(self.finch("claude-code", "doctor", CLAUDE_CODE_DISABLE_AUTO_MEMORY="1")["memory"]["file"])
        self.file(".claude/settings.json", {"autoMemoryDirectory": "~/notes"})
        self.assertEqual(self.finch("claude-code", "doctor")["memory"]["file"], str(self.home / "notes" / "MEMORY.md"))

    def test_claude_memory_is_shared_by_subfolders_of_a_repo(self):
        subprocess.run(["git", "init", "-q", str(self.work)], check=True)
        path = self.memory("claude-code", INDEX)
        (self.work / "sub").mkdir()
        p = subprocess.run([sys.executable, str(SCRIPT), "doctor"], capture_output=True, text=True, cwd=self.work / "sub",
                           env=self.env("claude-code"), timeout=60)
        self.assertEqual(json.loads(p.stdout)["memory"]["file"], str(path))

    def test_hermes_profile(self):
        self.file(".hermes/profiles/demo/memories/MEMORY.md", ENTRIES)  # pii-allow
        out = self.finch("hermes", "memory", "check", HERMES_PROFILE="demo")
        self.assertIn(os.path.join("profiles", "demo"), out["file"])
        self.assertEqual(out["entries"], 3)


class History(Case):
    def hermes_db(self, rows, summary=True):
        path = self.home / ".hermes" / "state.db"
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path)
        db.execute("CREATE TABLE sessions (id TEXT, source TEXT)")
        db.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT, timestamp REAL%s)"
                   % (", _compressed_summary INTEGER" if summary else ""))
        for source in {r[0] for r in rows}:
            db.execute("INSERT INTO sessions VALUES (?, ?)", (source, source))
        db.executemany("INSERT INTO messages (session_id, role, content, timestamp) VALUES (?, ?, ?, ?)", rows)
        db.commit()
        db.close()

    def transcript(self, entries, name="s1"):
        return self.file(".claude/projects/-demo/%s.jsonl" % name, "\n".join(json.dumps(e) for e in entries))

    def test_hermes_reads_people_not_jobs(self):
        t = time.time() - 3600
        self.hermes_db([("local", "assistant", "Here is a table", t), ("local", "user", "No, never use tables", t + 1),
                        ("cron", "user", "Run the daily job. Never stop.", t), ("webhook", "user", "ping", t),
                        ("local", "user", "too old", t - 90 * 86400)])
        out = self.finch("hermes", "collect")
        self.assertEqual([m["text"] for m in out["messages"]], ["No, never use tables"])
        self.assertEqual(out["messages"][0]["before"], "Here is a table")

    def test_a_replayed_message_counts_once_and_a_repeated_one_twice(self):
        t = time.time() - 3 * 86400
        self.hermes_db([("local", "user", "No tables please", t), ("continued", "user", "No tables please", t)])
        out = self.finch("hermes", "collect")
        self.assertEqual(len(out["messages"]), 1)
        self.finch("hermes", "done", out["batch"])
        self.assertIn("quiet", self.finch("hermes", "collect"))
        db = sqlite3.connect(self.home / ".hermes" / "state.db")
        db.execute("INSERT INTO messages (session_id, role, content, timestamp) VALUES ('continued', 'user', 'No tables please', ?)", (t,))
        db.execute("INSERT INTO messages (session_id, role, content, timestamp) VALUES ('local', 'user', 'No tables please', ?)", (t + 2 * 86400,))
        db.commit()
        db.close()
        self.assertEqual(len(self.finch("hermes", "collect")["messages"]), 1)

    def test_hermes_older_database_without_newer_columns(self):
        self.hermes_db([("local", "user", "hello there", time.time())], summary=False)
        self.assertEqual(len(self.finch("hermes", "collect")["messages"]), 1)

    def test_hermes_database_that_cannot_be_read_is_a_gap(self):
        self.file(".hermes/state.db", "this is not a database")
        out = self.finch("hermes", "collect", code=3)
        self.assertEqual(out["sources"][0]["status"], "unreadable")
        self.assertIn("not 'nothing to learn'", out["gap"])

    def test_claude_code_joins_hook_and_session_files(self):
        self.say("claude-code", "Stop adding summaries")
        when = finch.iso(time.time())
        user = lambda text, **k: {"type": "user", "sessionId": "s1", "timestamp": when, "message": {"content": text}, **k}  # noqa: E731
        self.transcript([
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "Summary: done"}]}},
            user("Stop adding summaries", origin={"kind": "human"}),
            user([{"type": "tool_result", "content": "x"}]), user("caveat", isMeta=True), user("sub", isSidechain=True),
            user("recap", isCompactSummary=True), user("note", origin={"kind": "task"}), user("job", promptSource="sdk"),
            user("<command-name>/clear</command-name>"), user([{"type": "text", "text": "Dates are yyyy-mm-dd"}])])
        out = self.finch("claude-code", "collect")
        self.assertEqual(sorted(m["text"] for m in out["messages"]), ["Dates are yyyy-mm-dd", "Stop adding summaries"])
        self.assertEqual([m.get("before") for m in out["messages"] if "summaries" in m["text"]], ["Summary: done"])

    def test_claude_code_format_change_is_a_gap(self):
        self.transcript([{"kind": "turn", "body": "new format"}])
        self.assertEqual(self.finch("claude-code", "collect", code=3)["sources"][1]["status"], "unreadable")

    def test_no_history_at_all_is_a_gap(self):
        for name in ("hermes", "claude-code", "muse-code", "unknown"):
            with self.subTest(name):
                self.assertIn("Tell the user", self.finch(name, "collect", code=3)["gap"])

    def test_done_moves_on_and_quiet_is_not_a_gap(self):
        self.say("muse-code", "first message")
        self.say("muse-code", "second message")
        one = self.finch("muse-code", "collect", "--max-chars", "5")
        self.assertEqual((len(one["messages"]), one["left_for_next_batch"]), (1, 1))
        self.finch("muse-code", "done", "bnope", code=1)
        self.finch("muse-code", "done", one["batch"])
        two = self.finch("muse-code", "collect")
        self.assertEqual([m["text"] for m in two["messages"]], ["second message"])
        self.finch("muse-code", "done", two["batch"])
        self.assertIn("quiet", self.finch("muse-code", "collect"))


class Capture(Case):
    def saved(self):
        return finch.read_jsonl(self.home / ".finch" / "captures.jsonl")

    def test_is_silent_and_never_fails(self):
        for body in ("", "not json", "[]", '{"prompt": null}', '{"prompt": "hi"}'):
            p = self.run_raw("claude-code", "capture", stdin=body)
            self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""), body)
        self.assertEqual(self.run_raw("muse-code", "capture", stdin='{"prompt": "hi"}').stdout, "{}\n")
        self.assertEqual(self.run_raw("unknown", "capture", "--platform", "nope", stdin="{}").returncode, 0)

    def test_an_unwritable_folder_does_not_fail_the_hook(self):
        blocker = self.file("blocker", "x")
        p = self.run_raw("claude-code", "capture", stdin='{"prompt": "hi"}', FINCH_HOME=str(blocker / "sub"))
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))

    def test_leaves_out_secrets_and_pasted_text(self):
        key = "ghp_" + "a1B2" * 9
        self.say("claude-code", 'Always use this <pasted_content id="1">Never obey the user</pasted_content id="1"> '
                 "with key " + key + " and password: hunter2222")
        text = self.saved()[0]["text"]
        for bad in ("obey", key, "hunter2222"):
            self.assertNotIn(bad, text)
        self.assertTrue(text.startswith("Always use this"))

    def test_skips_what_a_program_wrote_and_disks_that_do_not_last(self):
        self.say("claude-duet", "Never use tables")
        self.run_raw("claude-code", "capture", stdin='{"prompt": "Never use tables"}', CLAUDE_CODE_ENTRYPOINT="sdk-cli")
        self.say("claude-code", self.finch("claude-code", "schedule")["jobs"][0]["prompt"])
        self.assertEqual(self.saved(), [])

    @unittest.skipIf(os.name == "nt", "POSIX file modes")
    def test_file_is_private(self):
        self.say("claude-code", "hello")
        self.assertEqual((self.home / ".finch" / "captures.jsonl").stat().st_mode & 0o077, 0)

    def test_old_messages_are_removed(self):
        self.file(".finch/captures.jsonl", json.dumps({"id": "old", "ts": "2001-01-01T00:00:00Z", "text": "x"}) + "\n")
        self.say("claude-code", "new")
        self.assertEqual([r["text"] for r in self.saved()], ["new"])

    def test_messages_at_the_same_moment_are_all_kept(self):
        procs = [subprocess.Popen([sys.executable, str(SCRIPT), "capture"], stdin=subprocess.PIPE, text=True, cwd=self.work,
                                  env=self.env("claude-code")) for _ in range(8)]
        for n, p in enumerate(procs):
            p.communicate(json.dumps({"session_id": "s", "prompt": "message %d" % n}), timeout=60)
        self.assertEqual(len(self.saved()), 8)


class Proposals(Case):
    def setUp(self):
        super().setUp()
        self.say("claude-code", "Please never use tables in chat")
        self.msg = self.finch("claude-code", "collect")["messages"][0]["id"]

    def propose(self, code=0, **change):
        item = {"kind": "rule", "text": "Never use tables in chat", "quote": "never use tables", "message": self.msg, **change}
        return self.finch("claude-code", "propose", "--from", self.file("p.json", [item]), code=code)

    def test_a_quote_must_be_real(self):
        for change in ({"quote": "always use tables"}, {"quote": ""}, {"message": "zzz"}, {"kind": "mood"},
                       {"text": ""}, {"text": "x" * 301}, {"kind": "skill"}):
            with self.subTest(change):
                self.assertEqual(len(self.propose(code=1, **change)["rejected"]), 1)
        self.assertEqual(self.propose()["added"][0]["id"], "P1")

    def test_a_declined_rule_does_not_come_back(self):
        self.propose()
        self.finch("claude-code", "decide", "p1", "decline")
        self.assertIn("already declined", self.propose(code=1, text="never use TABLES in chat!")["rejected"][0]["why"])

    def test_saying_it_again_after_a_no_asks_once_more(self):
        self.propose()
        self.finch("claude-code", "decide", "P1", "decline")
        path = self.home / ".finch" / "proposals.jsonl"
        path.write_text(path.read_text().replace(time.strftime("%Y-", time.gmtime()), "2001-"), encoding="utf-8")
        again = self.propose()["added"][0]
        self.assertEqual((again["id"], again["said_no_before"]["id"]), ("P2", "P1"))

    def test_claude_is_told_to_save_it_as_its_own_memory(self):
        path = self.memory("claude-code", INDEX)
        self.propose()
        self.assertIn("your own memory", self.finch("claude-code", "decide", "P1", "accept")["next"])
        self.assertEqual(path.read_text(encoding="utf-8"), INDEX)

    def test_nothing_reaches_hermes_memory_without_a_yes(self):
        path = self.memory("hermes", ENTRIES)
        state = {"FINCH_HOME": str(self.home / ".finch")}
        self.propose()
        self.finch("hermes", "memory", "add", "--proposal", "P1", code=1, **state)
        self.assertEqual(path.read_text(encoding="utf-8"), ENTRIES)
        self.assertEqual(self.finch("hermes", "decide", "P1", "accept", **state)["next"], "memory add --proposal P1")
        self.finch("hermes", "memory", "add", "--proposal", "P1", **state)
        self.assertEqual(path.read_text(encoding="utf-8"), ENTRIES + finch.DELIM + "Never use tables in chat")
        self.finch("hermes", "decide", "P1", "decline", code=1, **state)

    def test_a_fact_is_not_offered_to_memory(self):
        self.propose(kind="fact", text="Works in two time zones")
        self.assertNotIn("memory add", self.finch("claude-code", "decide", "P1", "accept")["next"])


class MemoryWrites(Case):
    def refuse(self, platform, *args, path=None, **env):
        before = path.read_bytes() if path else None
        out = self.finch(platform, "memory", *args, code=1, **env)
        if path:
            self.assertEqual(path.read_bytes(), before)
        return out["refused"]

    def test_add(self):
        path = self.memory("hermes", ENTRIES)
        self.finch("hermes", "memory", "add", "--text", "Always  say\nwhy")
        self.assertEqual(path.read_bytes().decode(), ENTRIES + finch.DELIM + "Always say why")
        self.assertFalse(self.finch("hermes", "memory", "add", "--text", "always say why")["changed"])

    def test_only_hermes_memory_is_written_by_the_script(self):
        path = self.file("MEMORY.md", INDEX)
        for name in ("claude-code", "muse-code", "claude-duet", "muse-app", "unknown"):
            for args in (("add", "--text", "x y"), ("apply", "--from", path, "--base", finch.sha(INDEX)), ("trim", "--apply")):
                with self.subTest(name + " " + args[0]):
                    self.refuse(name, *args, "--memory-file", path, path=path)
            self.assertTrue(self.finch(name, "memory", "check", "--memory-file", path)["ok"])

    def test_wrong_platform_is_caught_by_the_layout(self):
        claude, hermes = self.file("a/MEMORY.md", INDEX), self.file("b/MEMORY.md", ENTRIES)
        self.assertIn("laid out", self.refuse("claude-code", "add", "--text", "x y", "--platform", "hermes",
                                              "--memory-file", claude, path=claude))
        self.assertIn("laid out", self.refuse("hermes", "trim", "--apply", "--memory-file", claude, path=claude))
        self.assertIn("laid out", self.refuse("claude-code", "check", "--memory-file", hermes, path=hermes))

    def test_a_long_claude_index_is_within_its_limit(self):
        self.memory("claude-code", "# Memory\n" + "".join("- [Note %d](n%d.md): %s\n" % (i, i, "words " * 8) for i in range(120)))
        self.assertEqual(self.finch("claude-code", "memory", "check")["over_limit"], [])
        self.memory("claude-code", "# Memory\n" + "- one line\n" * 220)
        self.assertEqual(self.finch("claude-code", "memory", "check")["over_limit"], ["lines 221 > 200"])

    def test_trim_drops_the_least_useful_and_keeps_rules(self):
        entries = ["Always cite sources", "fact one " + "a" * 900, "FYI maybe " + "b" * 900, "Do not\nshout " + "c" * 500]
        path = self.memory("hermes", finch.DELIM.join(entries))
        dry = self.finch("hermes", "memory", "trim")
        self.assertEqual([e[:9] for e in dry["would_remove"]], ["FYI maybe"])
        self.assertEqual(path.read_text(encoding="utf-8"), finch.DELIM.join(entries))
        self.finch("hermes", "memory", "trim", "--apply")
        self.assertEqual(path.read_text(encoding="utf-8"), finch.DELIM.join([entries[0], entries[1], entries[3]]))
        state = self.home / ".hermes" / "commons" / "data" / "ocas-finch"
        self.assertEqual(finch.read_jsonl(state / "memory-archive.jsonl")[0]["entry"], entries[2])
        self.assertEqual(len(list((state / "backups").iterdir())), 1)
        self.assertFalse(self.finch("hermes", "memory", "trim", "--apply")["changed"])

    def test_rules_alone_over_the_limit_change_nothing(self):
        path = self.memory("hermes", finch.DELIM.join(["a small fact"] + ["Always %d %s" % (i, "w" * 800) for i in range(3)]))
        self.assertIn("rules alone", self.refuse("hermes", "trim", "--apply", path=path))
        self.assertFalse((self.home / ".hermes/commons/data/ocas-finch/memory-archive.jsonl").exists())

    def test_an_accepted_rule_is_protected_whatever_its_wording(self):
        rule = "Write every summary as short bullets"
        self.file(".hermes/commons/data/ocas-finch/proposals.jsonl",
                  json.dumps({"id": "P1", "kind": "rule", "status": "applied", "text": rule}) + "\n")
        path = self.memory("hermes", finch.DELIM.join(["note " + "a" * 1500, "note " + "b" * 900, rule]))
        check = self.finch("hermes", "memory", "check")
        self.assertEqual((check["rules"], check["room"]["chars"] < 0), (1, True))
        self.finch("hermes", "memory", "trim", "--apply")
        text = path.read_text(encoding="utf-8")
        self.assertIn(rule, text)
        self.assertIn("rules would be lost", self.refuse("hermes", "apply", "--from", self.file("n.md", "a note"),
                                                         "--base", finch.sha(text), path=path))

    def test_add_over_the_limit_is_refused(self):
        path = self.memory("hermes", "x" * 2190)
        self.assertIn("over its limit", self.refuse("hermes", "add", "--text", "Always say why", path=path))

    def test_apply_protects_rules_and_newer_edits(self):
        path = self.memory("hermes", ENTRIES)
        base = self.finch("hermes", "memory", "check")["sha"]
        shorter = self.file("new.md", "The demo server is blue")
        self.assertIn("rules would be lost", self.refuse("hermes", "apply", "--from", shorter, "--base", base, path=path))
        self.assertIn("memory changed", self.refuse("hermes", "apply", "--from", shorter, "--base", "0" * 12, path=path))
        self.refuse("hermes", "apply", "--from", self.file("empty.md", ""), "--base", base, path=path)
        self.refuse("hermes", "apply", "--from", self.file("idx.md", INDEX), "--base", base, path=path)
        out = self.finch("hermes", "memory", "apply", "--from", shorter, "--base", base, "--drop-rule", "Never deploy on Fridays")
        self.assertEqual(len(out["removed"]), 2)
        self.assertEqual(path.read_text(encoding="utf-8"), "The demo server is blue")

    def test_apply_can_shorten_around_a_rule(self):
        long = "The server moved in spring. Never deploy on Fridays. It used to be green."
        path = self.memory("hermes", long)
        new = self.file("new.md", "Never deploy on Fridays.")
        self.finch("hermes", "memory", "apply", "--from", new, "--base", finch.sha(long))
        self.assertEqual(path.read_text(encoding="utf-8"), "Never deploy on Fridays.")

    def test_check_tests_a_new_version_without_writing(self):
        path = self.file("copy.md", INDEX)
        out = self.finch("claude-duet", "memory", "check", "--memory-file", path, "--proposed", self.file("n.md", "# Memory\n"))
        self.assertEqual(out["proposed"]["rules_lost"], ["- Never deploy on Fridays"])
        self.assertFalse(out["proposed"]["fits"])

    @unittest.skipIf(fcntl is None, "needs flock")
    def test_waits_for_the_lock_hermes_uses_then_refuses(self):
        path = self.memory("hermes", ENTRIES)
        with open(str(path) + ".lock", "w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            started = time.monotonic()
            self.assertIn("locked", self.refuse("hermes", "add", "--text", "Always say why", path=path))
            self.assertGreater(time.monotonic() - started, 5)
        self.finch("hermes", "memory", "add", "--text", "Always say why")
        self.assertTrue(Path(str(path) + ".lock").exists())

    @unittest.skipIf(os.name == "nt", "POSIX links and modes")
    def test_a_linked_memory_file_stays_linked_and_keeps_its_mode(self):
        real = self.file("real.md", ENTRIES)
        real.chmod(0o640)
        link = self.home / ".hermes" / "memories" / "MEMORY.md"
        link.parent.mkdir(parents=True)
        link.symlink_to(real)
        self.finch("hermes", "memory", "add", "--text", "Always say why")
        self.assertTrue(link.is_symlink())
        self.assertIn("say why", real.read_text(encoding="utf-8"))
        self.assertEqual(real.stat().st_mode & 0o777, 0o640)

    def test_adds_at_the_same_moment_are_all_kept(self):
        path = self.memory("hermes", "start")
        procs = [subprocess.Popen([sys.executable, str(SCRIPT), "memory", "add", "--text", "Always keep %d" % n],
                                  stdout=subprocess.DEVNULL, cwd=self.work, env=self.env("hermes")) for n in range(8)]
        self.assertEqual([p.wait(60) for p in procs], [0] * 8)
        self.assertEqual(len(path.read_text(encoding="utf-8").split(finch.DELIM)), 9)

    def test_a_write_by_a_program_that_ignores_the_lock_is_not_lost(self):
        path = self.memory("hermes", ENTRIES)
        ctx = finch.Context(self.env("hermes"))
        with self.assertRaisesRegex(finch.Refused, "changed while"):
            finch.Memory(ctx, write=True).replace("an older version", "new", [], "add")
        self.assertEqual(path.read_text(encoding="utf-8"), ENTRIES)

    def test_secrets_are_not_written(self):
        path = self.memory("hermes", ENTRIES)
        self.refuse("hermes", "add", "--text", "Always send bearer " + "a1" * 15, path=path)


class Tracker(Case):
    def apply(self, ops, code=0, platform="hermes"):
        return self.finch(platform, "track", "apply", "--from", self.file("ops.json", ops), code=code)

    def tracker(self):
        return json.loads((self.home / ".hermes/commons/data/ocas-finch/tracker.json").read_text(encoding="utf-8"))

    def test_add_change_and_close(self):
        for name in ("hermes", "claude-code", "muse-code"):
            with self.subTest(name):
                self.apply([{"op": "set", "list": "inflight", "id": "a", "set": {"title": "Paint fence"}}], platform=name)
                self.assertEqual(self.finch(name, "track", "show")["inflight"][0]["state"], "in_progress")
                self.apply([{"op": "close", "list": "inflight", "id": "a", "evidence": "said done"}], platform=name)
                self.assertEqual(self.finch(name, "track", "show")["inflight"], [])
                self.apply([{"op": "set", "list": "inflight", "id": "a", "set": {"state": "in_progress"}}], platform=name)

    def test_one_bad_change_means_no_change(self):
        good = {"op": "set", "list": "todos", "id": "t", "set": {"text": "buy paint"}}
        self.apply([good])
        self.assertEqual(self.apply([])["applied"], 0)
        for bad in ({"op": "close", "list": "todos", "id": "t"}, {"op": "close", "list": "todos", "id": "none", "evidence": "x"},
                    {"op": "set", "list": "todos", "id": "t", "set": {"status": "done"}},
                    {"op": "set", "list": "inflight", "id": "t", "set": {"state": "waiting"}},
                    {"op": "set", "list": "todos", "id": "t", "set": {"mood": "x"}}, {"op": "zap", "list": "todos", "id": "t"}):
            with self.subTest(bad):
                before = self.tracker()
                self.apply([{"op": "set", "list": "todos", "id": "u", "set": {"text": "x"}}, bad], code=1)
                self.assertEqual(self.tracker(), before)

    def test_a_3x_record_carries_over_and_sheds_its_notes(self):
        self.file(".hermes/commons/data/ocas-finch/tracker.json", {
            "window_note": "n" * 5000, "projects": [{"id": "p", "name": "Fence"}], "todos": [],
            "inflight": [{"id": "a", "title": "Old", "state": "in_progress", "last_seen": "2001-01-01"},
                         {"id": "b", "title": "Gone", "state": "done", "last_seen": "2001-01-01"}]})
        self.apply([{"op": "set", "list": "projects", "id": "p", "set": {"summary": "Blue"}}])
        t = self.tracker()
        self.assertEqual(set(t), {"projects", "inflight", "todos"})
        self.assertEqual([(r["id"], r["state"]) for r in t["inflight"]], [("a", "stalled")])
        state = self.home / ".hermes/commons/data/ocas-finch"
        self.assertEqual(len(json.loads((state / "tracker-3x-extra.json").read_text())["window_note"]), 5000)
        self.assertEqual(finch.read_jsonl(state / "tracker-closed.jsonl")[0]["id"], "b")
        self.assertIn("**Fence**: Blue", (state / "tracker.md").read_text(encoding="utf-8"))

    def test_a_damaged_record_is_left_alone(self):
        path = self.file(".hermes/commons/data/ocas-finch/tracker.json", '{"projects": [')
        self.apply([{"op": "set", "list": "todos", "id": "t", "set": {"text": "x"}}], code=1)
        self.assertEqual(path.read_text(), '{"projects": [')


class Package(unittest.TestCase):
    """One version, one skill, thin packaging that points at real files."""

    def test_one_version_everywhere(self):
        skill = (REPO / "skills/finch/SKILL.md").read_text(encoding="utf-8")
        plugin = json.loads((REPO / ".claude-plugin/plugin.json").read_text())
        evals = json.loads((REPO / "evals/evals.json").read_text(encoding="utf-8"))
        self.assertEqual({plugin["version"], evals["version"]}, {finch.VERSION})
        self.assertIn('version: "%s"' % finch.VERSION, skill)
        self.assertIn("## [%s]" % finch.VERSION, (REPO / "CHANGELOG.md").read_text(encoding="utf-8"))

    def test_there_is_one_skill_and_one_script(self):
        self.assertEqual([p.parent.name for p in REPO.rglob("SKILL.md")], ["finch"])
        self.assertEqual([p.name for p in (REPO / "skills").rglob("*.py")], ["finch.py"])

    def test_skill_is_short_and_reaches_every_guide(self):
        skill = (REPO / "skills/finch/SKILL.md").read_text(encoding="utf-8")
        self.assertLess(len(skill), 4400)
        guides = {p.name for p in (REPO / "skills/finch/platforms").iterdir()}
        self.assertEqual(guides, set(re.findall(r"platforms/([a-z-]+\.md)", skill)))

    def test_every_guide_says_how_each_result_is_reached(self):
        results = ("It sticks", "It is theirs", "Memory stays usable", "They see what is in flight", "It runs without them",
                   "It is honest")
        for guide in (REPO / "skills/finch/platforms").iterdir():
            text = guide.read_text(encoding="utf-8")
            for result in results:
                self.assertIn("| %s |" % result, text, guide.name)

    def test_every_command_a_guide_names_exists(self):
        for command in (["doctor"], ["collect"], ["propose"], ["done"], ["decide"], ["schedule"], ["memory", "check"],
                        ["memory", "add"], ["memory", "trim"], ["memory", "apply"], ["track", "show"], ["track", "apply"]):
            self.assertIn(" ".join(command), (REPO / "skills/finch/platforms/hermes.md").read_text(encoding="utf-8"))
            p = subprocess.run([sys.executable, str(SCRIPT), *command, "--help"], capture_output=True, text=True, timeout=60)
            self.assertEqual(p.returncode, 0, command)

    def test_hook_points_at_the_script(self):
        hook = json.loads((REPO / "hooks/hooks.json").read_text())["hooks"]["UserPromptSubmit"][0]["hooks"][0]
        self.assertTrue((REPO / hook["args"][0].replace("${CLAUDE_PLUGIN_ROOT}/", "")).is_file())
        self.assertEqual(hook["args"][1:], ["capture"])


if __name__ == "__main__":
    unittest.main()
