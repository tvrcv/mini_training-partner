"""End-to-end tests: drive the hooks exactly as Claude Code would (JSON on stdin, JSON on stdout)."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "plugins" / "token-steward"
CLI = ROOT / "scripts" / "token_steward.py"
sys.path.insert(0, str(ROOT / "scripts"))

from steward import classifier, config, pricing  # noqa: E402

warnings.simplefilter("ignore", ResourceWarning)


class Session:
    """A fake Claude Code session with its own HOME, plugin data dir and transcript."""

    def __init__(self, settings=None):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.home = base / "home"
        (self.home / ".claude").mkdir(parents=True)
        if settings:
            (self.home / ".claude" / "settings.json").write_text(json.dumps(settings))
        self.data = base / "data"
        self.cwd = base / "proj"
        self.cwd.mkdir()
        self.transcript = base / "t.jsonl"
        self.transcript.touch()
        self.sid = "sess-1"
        self.n = 0

    def env(self):
        env = {k: v for k, v in os.environ.items()
               if k not in ("ANTHROPIC_MODEL", "CLAUDE_CODE_EFFORT_LEVEL", "TOKEN_STEWARD_CONFIG",
                            "CLAUDE_CODE_REMOTE")}
        # USERPROFILE is where Windows looks for the home folder.
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), CLAUDE_PLUGIN_DATA=str(self.data),
                   TOKEN_STEWARD_DEBUG="1")
        return env

    def hook(self, event, **extra):
        payload = {"session_id": self.sid, "transcript_path": str(self.transcript), "cwd": str(self.cwd),
                   "hook_event_name": event, **extra}
        name = {"SessionStart": "session-start", "UserPromptSubmit": "user-prompt-submit", "Stop": "stop"}[event]
        res = subprocess.run([sys.executable, str(CLI), "hook", name], input=json.dumps(payload),
                             capture_output=True, text=True, encoding="utf-8", env=self.env(), timeout=20)
        self.last_stderr = res.stderr
        assert res.returncode == 0, res.stderr
        return json.loads(res.stdout) if res.stdout.strip() else {}

    def cli(self, *args):
        return subprocess.run([sys.executable, str(CLI), *args], capture_output=True, text=True, encoding="utf-8",
                              env=self.env(), timeout=20).stdout

    def respond(self, model, inp=2000, out=800, cr=30000, cw=0, chunks=2):
        """Append one assistant API response (split over several lines, like the real transcript)."""
        self.n += 1
        with open(self.transcript, "a") as fh:
            for _ in range(chunks):
                fh.write(json.dumps({
                    "type": "assistant", "timestamp": "2026-11-24T10:00:00Z",
                    "message": {"id": f"msg_{self.n}", "model": model, "usage": {
                        "input_tokens": inp, "output_tokens": out,
                        "cache_read_input_tokens": cr, "cache_creation_input_tokens": cw}}}) + "\n")

    def user(self, text):
        with open(self.transcript, "a") as fh:
            fh.write(json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n")

    def turn(self, prompt, model, effort, **usage):
        out_prompt = self.hook("UserPromptSubmit", prompt=prompt)
        self.user(prompt)
        self.respond(model, **usage)
        out_stop = self.hook("Stop", effort={"level": effort}, stop_hook_active=False)
        return out_prompt, out_stop

    def ledger(self):
        p = self.data / "ledger.jsonl"
        return [json.loads(line) for line in p.read_text().splitlines()] if p.exists() else []


class ClassifierTests(unittest.TestCase):
    cfg = config.load_config()

    def cls(self, text):
        return classifier.classify(self.cfg, text)[0]

    def test_light_work(self):
        self.assertEqual(self.cls("Rephrase this email to the client so it sounds more formal"), "trivial")
        self.assertEqual(self.cls("translate this paragraph in french"), "trivial")
        self.assertIn(self.cls("Summarize these meeting notes into key takeaways for the partner"), ("trivial", "routine"))
        self.assertEqual(self.cls("Summarise this expert call transcript into key takeaways and quotes"), "routine")

    def test_heavy_work(self):
        self.assertEqual(self.cls("Design the system architecture for our pricing engine and walk through "
                                  "the trade-offs between event sourcing and CRUD"), "complex")
        self.assertEqual(self.cls("We have an intermittent race condition in the scheduler, find the root cause"), "complex")

    def test_ambiguous_stays_quiet(self):
        self.assertEqual(self.cls("why does the auth test fail on CI"), "general")
        self.assertEqual(self.cls("yes go ahead"), "continuation")
        self.assertEqual(self.cls("/compact"), "continuation")


class LabelledPromptTests(unittest.TestCase):
    """Accuracy on tests/fixtures/prompts.json. The hard rule: real work is never called light."""
    cfg = config.load_config()
    data = json.loads((Path(__file__).parent / "fixtures" / "prompts.json").read_text())
    LIGHT = ("trivial", "routine")

    def classes(self, label):
        return [(p, classifier.classify(self.cfg, p)[0]) for p in self.data[label]]

    def test_heavy_and_ambiguous_work_is_never_called_light(self):
        for label in ("heavy", "neutral"):
            wrong = [p for p, c in self.classes(label) if c in self.LIGHT]
            self.assertEqual(wrong, [], f"{label} prompts misread as light work")

    def test_light_work_recall(self):
        got = self.classes("light")
        recall = sum(c in self.LIGHT for _, c in got) / len(got)
        self.assertGreaterEqual(recall, 0.9, [p for p, c in got if c not in self.LIGHT])

    def test_complex_work_recall(self):
        got = self.classes("heavy")
        recall = sum(c == "complex" for _, c in got) / len(got)
        self.assertGreaterEqual(recall, 0.85, [p for p, c in got if c != "complex"])


class UseCaseTests(unittest.TestCase):
    cfg = config.load_config()
    data = json.loads((Path(__file__).parent / "fixtures" / "prompts.json").read_text())

    def case(self, text):
        c = classifier.match_use_case(self.cfg, text)
        return c["id"] if c else None

    def test_named_tasks(self):
        self.assertEqual(self.case("Make this email to the client more formal and cut it to five lines"), "email-polish")
        self.assertEqual(self.case("Build an issue tree for why the client's margins fell 4 points"), "issue-tree")
        self.assertEqual(self.case("Summarise this expert call transcript into key takeaways"), "interview-summary")
        self.assertEqual(self.case("Write an XLOOKUP that pulls revenue by client ID"), "excel-formula")
        self.assertEqual(self.case("Check this DCF for logic errors"), "model-review")

    def test_most_light_work_gets_a_named_task(self):
        light = self.data["light"]
        named = [p for p in light if self.case(p)]
        self.assertGreaterEqual(len(named) / len(light), 0.7, [p for p in light if not self.case(p)])

    def test_heavy_work_never_maps_to_a_light_task(self):
        wrong = []
        for p in self.data["heavy"]:
            c = classifier.match_use_case(self.cfg, p)
            if c and c["tier"] < 3:
                wrong.append((p, c["id"]))
        self.assertEqual(wrong, [])


class CrossPlatformTests(unittest.TestCase):
    """Windows may run hooks and commands in PowerShell 5.1, which has no ||, && or POSIX redirection."""

    def test_hooks_use_exec_form(self):
        hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]
        for event, groups in hooks.items():
            for g in groups:
                for h in g["hooks"]:
                    self.assertIn("args", h, f"{event} hook must use exec form (command + args)")
                    self.assertNotRegex(h["command"], r"\s", f"{event}: command must be a bare executable")

    def test_commands_have_no_shell_operators(self):
        import re
        for f in (ROOT / "commands").glob("*.md"):
            for line in re.findall(r"!`([^`]*)`", f.read_text()):
                for op in ("||", "&&", " > ", " | ", "$("):
                    self.assertNotIn(op, line, f"{f.name} uses {op!r}, which breaks in PowerShell 5.1")

    def test_statusline_command_per_platform(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("ts_cli", CLI)
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        win = cli._statusline_command("C:\\Py\\python.exe", "C:\\Users\\T\\.claude\\sl.py", "win32")
        self.assertEqual(win, "C:/Py/python.exe C:/Users/T/.claude/sl.py")
        spaced = cli._statusline_command("C:\\Program Files\\python.exe", "C:\\sl.py", "win32")
        self.assertTrue(spaced.startswith('& "C:/Program Files/python.exe"'))
        self.assertNotIn("||", cli._statusline_command("/usr/bin/python3", "/x/sl.py", "darwin"))


class PythonCompatibilityTests(unittest.TestCase):
    def test_code_parses_as_python_3_8(self):
        """Some corporate machines still have old Pythons; keep the syntax 3.8-compatible."""
        import ast
        files = list((ROOT / "scripts").rglob("*.py")) + list((ROOT.parents[1] / "tools").glob("*.py"))
        for f in files:
            ast.parse(f.read_text(encoding="utf-8"), filename=str(f), feature_version=(3, 8))


class PricingTests(unittest.TestCase):
    cfg = config.load_config()

    def test_resolution(self):
        r = lambda m: pricing.resolve_model(self.cfg, m)  # noqa: E731
        self.assertEqual(r("claude-opus-5-5[1m]"), "claude-opus-5-5")
        self.assertEqual(r("opus"), "claude-opus-5-5")
        self.assertEqual(r("us.anthropic.claude-sonnet-5-5"), "claude-sonnet-5-5")
        self.assertEqual(r("claude-opus-5"), "claude-opus-5")
        self.assertIsNone(r("gpt-5"))

    def test_cost(self):
        c = pricing.cost(self.cfg, "claude-opus-5-5", {"input": 1_000_000, "output": 1_000_000})
        self.assertAlmostEqual(c, 24.0)

    def test_counterfactual_effort_scaling(self):
        u = {"input": 0, "output": 1_000_000, "cache_write": 0, "cache_read": 0}
        # 1M output tokens at medium on Sonnet would be 1.5M at high on Opus: 1.5 * $20
        self.assertAlmostEqual(pricing.counterfactual_cost(self.cfg, u, "medium", "claude-opus-5-5", "high"), 30.0)


class HookFlowTests(unittest.TestCase):
    def test_nudge_then_switch_then_thanks(self):
        s = Session(settings={"model": "opus"})
        start = s.hook("SessionStart", source="startup", model="claude-opus-5-5")
        self.assertIn("Match the model to the task", start["systemMessage"])

        # First request: real work on Opus, no tip.
        p, _ = s.turn("Design the data model for the engagement tracker and explain the trade-offs",
                      "claude-opus-5-5", "high")
        self.assertEqual(p, {})

        # Light request on Opus @ high: a tip, never a block.
        p, stop = s.turn("Rephrase this email to the client so it sounds more formal", "claude-opus-5-5", "high")
        self.assertIn("systemMessage", p)
        self.assertNotIn("decision", p)
        self.assertIn("/model haiku", p["systemMessage"])
        self.assertIn("running as-is", p["systemMessage"])
        self.assertNotIn("systemMessage", stop)  # ran at baseline: nothing saved, nothing claimed

        # User follows the tip; the next completed task is thanked and counted as accepted.
        _, stop = s.turn("Now shorten the second paragraph", "claude-haiku-5-5", "low")
        self.assertIn("first tip acted on", stop["systemMessage"])
        self.assertEqual(stop["systemMessage"].count("Thank"), 1)
        self.assertIn("Opus 5.5 @ high", stop["systemMessage"])
        rows = s.ledger()
        self.assertEqual(len(rows), 3)
        self.assertTrue(rows[-1]["nudge_accepted"])
        self.assertGreater(rows[-1]["savings"], 0)
        self.assertEqual(rows[0]["savings"], 0)  # baseline config itself saves nothing

        report = s.cli("report")
        self.assertIn("All time", report)
        self.assertIn("acted on: 1", report)

    def test_cooldown_and_backoff(self):
        s = Session()
        s.hook("SessionStart", source="startup", model="claude-opus-5-5")
        shown = 0
        for i in range(20):
            p, _ = s.turn(f"proofread this sentence number {i} please", "claude-opus-5-5", "high")
            shown += "systemMessage" in p
        # min_prompts_between_nudges + back-off after 3 ignored tips keeps this sparse.
        self.assertLessEqual(shown, 3)
        self.assertGreaterEqual(shown, 1)

    def test_no_nudge_on_right_sized_or_complex(self):
        s = Session()
        p, _ = s.turn("Rephrase this email so it sounds friendlier", "claude-haiku-5-5", "low")
        self.assertEqual(p, {})
        p, _ = s.turn("Rephrase this email to be warmer", "claude-haiku-5-5", "low")
        self.assertEqual(p, {})

    def test_snooze_silences(self):
        s = Session()
        s.cli("snooze", "2")
        s.turn("warm-up question about the deck", "claude-opus-5-5", "high")
        p, _ = s.turn("Rephrase this email to the client so it sounds more formal", "claude-opus-5-5", "high")
        self.assertEqual(p, {})
        self.assertEqual(len(s.ledger()), 2)  # still measured

    def test_confirm_mode_holds_once(self):
        s = Session()
        override = Path(s.tmp.name) / "org.json"
        override.write_text(json.dumps({"nudge": {"mode": "confirm"}}))
        os.environ["TOKEN_STEWARD_CONFIG"] = str(override)
        try:
            env = s.env()
            env["TOKEN_STEWARD_CONFIG"] = str(override)
            s.env = lambda: env
            s.turn("warm-up question about the deck", "claude-opus-5-5", "max")
            prompt = "Fix the typo in this slide title please"
            first = s.hook("UserPromptSubmit", prompt=prompt)
            self.assertEqual(first.get("decision"), "block")
            again = s.hook("UserPromptSubmit", prompt=prompt)
            self.assertEqual(again, {})
        finally:
            os.environ.pop("TOKEN_STEWARD_CONFIG", None)

    def test_dedupes_streamed_lines_and_does_not_double_count(self):
        s = Session()
        s.hook("UserPromptSubmit", prompt="summarize these notes for the partner")
        s.respond("claude-sonnet-5-5", inp=1000, out=500, cr=0, chunks=4)
        s.hook("Stop", effort={"level": "medium"})
        s.hook("Stop", effort={"level": "medium"})  # e.g. a second Stop with no new responses
        rows = s.ledger()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["tokens"]["output"], 500)
        self.assertAlmostEqual(rows[0]["cost"], (1000 * 2 + 500 * 10) / 1e6, places=6)

    def test_unrelated_settings_write_is_not_a_model_switch(self):
        s = Session(settings={"model": "opus"})
        s.hook("SessionStart", source="startup", model="claude-haiku-5-5")
        s.turn("warm-up question about the deck", "claude-haiku-5-5", "low")
        # A theme change rewrites settings.json without changing "model".
        (s.home / ".claude" / "settings.json").write_text(json.dumps({"model": "opus", "theme": "dark"}))
        s.hook("UserPromptSubmit", prompt="hello there")
        state = json.loads((s.data / "sessions" / f"{s.sid}.json").read_text())
        self.assertEqual(state["predicted_model"], "claude-haiku-5-5")

    def test_real_model_switch_in_settings_is_detected(self):
        s = Session(settings={"model": "haiku"})
        s.hook("SessionStart", source="startup", model="claude-haiku-5-5")
        s.turn("warm-up question about the deck", "claude-haiku-5-5", "low")
        (s.home / ".claude" / "settings.json").write_text(json.dumps({"model": "opus"}))  # /model opus
        s.hook("UserPromptSubmit", prompt="hello there")
        state = json.loads((s.data / "sessions" / f"{s.sid}.json").read_text())
        self.assertEqual(state["predicted_model"], "claude-opus-5-5")

    def test_upgrade_tip_for_complex_work_on_light_setup(self):
        s = Session()
        s.turn("warm-up question about the deck", "claude-haiku-5-5", "low")
        p = s.hook("UserPromptSubmit", prompt="Build an issue tree for why the client's margins fell 4 points")
        self.assertIn("This looks like issue trees and hypotheses", p["systemMessage"])
        self.assertIn("For this kind of task, Opus 5.5 at high effort", p["systemMessage"])
        self.assertIn("/model opus", p["systemMessage"])
        self.assertIn("running as-is", p["systemMessage"])
        self.assertNotIn("decision", p)
        # Already on Opus at high: nothing to say.
        s2 = Session()
        s2.turn("warm-up question about the deck", "claude-opus-5-5", "high")
        self.assertEqual(s2.hook("UserPromptSubmit", prompt="Build an issue tree for the margin decline"), {})

    def test_milestone_celebration(self):
        from steward.hooks import milestone_crossed
        self.assertEqual(milestone_crossed([1, 5, 10], 0.9, 1.2), 1)
        self.assertEqual(milestone_crossed([1, 5, 10], 4.0, 11.0), 10)
        self.assertIsNone(milestone_crossed([1, 5, 10], 1.2, 4.9))
        # Usage framing (default): milestones count right-sized tasks.
        s = Session()
        override = Path(s.tmp.name) / "org.json"
        override.write_text(json.dumps({"celebrations": {"milestones_right_sized_tasks": [2]}}))
        env = s.env()
        env["TOKEN_STEWARD_CONFIG"] = str(override)
        s.env = lambda: env
        s.turn("Summarise these notes for the partner", "claude-sonnet-5-5", "medium")
        # The second right-sized task crosses the milestone; a milestone bypasses the thanks cooldown.
        _, stop = s.turn("Summarise this memo for the partner", "claude-sonnet-5-5", "medium")
        self.assertIn("Milestone: you've now right-sized 2 tasks", stop["systemMessage"])
        self.assertNotIn("$", stop["systemMessage"])

        # Dollar framing: a big right-sized task crosses the $1 milestone in one go.
        s = Session()
        override = Path(s.tmp.name) / "org.json"
        override.write_text(json.dumps({"framing": "dollars"}))
        env = s.env()
        env["TOKEN_STEWARD_CONFIG"] = str(override)
        s.env = lambda: env
        _, stop = s.turn("Summarise these 20 analyst reports for the partner", "claude-sonnet-5-5", "medium",
                         inp=200000, out=40000, cr=0)
        self.assertIn("Milestone", stop["systemMessage"])
        self.assertIn("$1", stop["systemMessage"])

    def test_weekly_recap_in_banner(self):
        s = Session()
        s.turn("Summarise these 20 analyst reports for the partner", "claude-sonnet-5-5", "medium", inp=50000, out=5000)
        banner = s.hook("SessionStart", source="startup", model="claude-opus-5-5")
        self.assertIn("Last 7 days", banner["systemMessage"])
        self.assertIn("across 1 task, 1 of them right-sized", banner["systemMessage"])

    def test_ledger_rotation_keeps_history(self):
        from steward import store
        s = Session()
        env = s.env()
        old = dict(os.environ)
        os.environ.update(CLAUDE_PLUGIN_DATA=env["CLAUDE_PLUGIN_DATA"])
        try:
            store.LEDGER_ROTATE_BYTES, saved = 100, store.LEDGER_ROTATE_BYTES
            for i in range(5):
                store.append_ledger({"ts": i, "savings": 0.1, "tokens": {}})
            store.LEDGER_ROTATE_BYTES = saved
            self.assertEqual(len(store.read_ledger()), 5)
            self.assertTrue(list(s.data.glob("ledger-*.jsonl")))
            self.assertLessEqual(len(store.read_ledger_tail()), 5)
        finally:
            os.environ.clear()
            os.environ.update(old)

    def test_cloud_sessions_point_at_the_model_menu(self):
        s = Session()
        env = s.env()
        env["CLAUDE_CODE_REMOTE"] = "true"
        s.env = lambda: env
        s.turn("warm-up question about the deck", "claude-opus-5-5", "high")
        p = s.hook("UserPromptSubmit", prompt="Rephrase this email to the client so it sounds more formal")
        self.assertIn("pick Haiku in the model menu", p["systemMessage"])
        self.assertNotIn("/model", p["systemMessage"])

    def test_commands_read_the_hooks_data(self):
        """Slash commands don't get CLAUDE_PLUGIN_DATA; they must still see what the hooks recorded."""
        s = Session()
        s.data = s.home / ".claude" / "plugins" / "data" / "token-steward-synced"
        s.turn("Summarise these meeting notes for the partner", "claude-haiku-5-5", "low")
        bare = {k: v for k, v in s.env().items() if k != "CLAUDE_PLUGIN_DATA"}
        run = lambda *a: subprocess.run([sys.executable, str(CLI), *a], capture_output=True, text=True, encoding="utf-8",
                                        env=bare, timeout=20).stdout  # noqa: E731
        # As the commands call it: data folder passed explicitly.
        self.assertIn("All time", run("--data-dir", str(s.data), "report"))
        self.assertIn("| low |", run("--data-dir", str(s.data), "report", "--calibration"))
        # Placeholder left unsubstituted, or no flag at all: found on disk.
        self.assertIn("All time", run("--data-dir", "${CLAUDE_PLUGIN_DATA}", "report"))
        self.assertIn("All time", run("report"))
        # Snooze from a command must silence the hooks.
        run("--data-dir", str(s.data), "snooze", "1")
        p, _ = s.turn("Rephrase this email to the client so it sounds more formal", "claude-opus-5-5", "high")
        self.assertEqual(p, {})

    def test_limits_from_status_line_appear_in_tips(self):
        s = Session()
        # The status line script saves the plan-limit numbers Claude Code gives it.
        status_in = {"model": {"display_name": "Opus 5.5"},
                     "rate_limits": {"five_hour": {"used_percentage": 23.5, "resets_at": time.time() + 3600},
                                     "seven_day": {"used_percentage": 41.2, "resets_at": time.time() + 86400}}}
        out = subprocess.run([sys.executable, str(ROOT / "scripts" / "statusline.py")], input=json.dumps(status_in),
                             capture_output=True, text=True, encoding="utf-8", env=s.env(), timeout=20).stdout
        self.assertIn("week 41%", out)
        self.assertIn("session 24%", out)
        s.turn("warm-up question about the deck", "claude-opus-5-5", "high")
        p = s.hook("UserPromptSubmit", prompt="Rephrase this email to the client so it sounds more formal")
        self.assertIn("41% of this week's limit", p["systemMessage"])
        self.assertIn("less of your usage limit (estimate)", p["systemMessage"])
        self.assertNotIn("$", p["systemMessage"])
        rows = s.ledger()
        self.assertEqual(rows[-1]["limits_pct"]["seven_day"], 41.2)

    def test_setup_statusline(self):
        s = Session(settings={"model": "opus"})
        out = s.cli("setup-statusline")
        self.assertIn("status line is on", out)
        settings = json.loads((s.home / ".claude" / "settings.json").read_text())
        self.assertEqual(settings["model"], "opus")  # other settings kept
        self.assertIn("token-steward", settings["statusLine"]["command"])
        self.assertTrue((s.home / ".claude" / "token-steward" / "statusline.py").exists())
        # Never replaces someone else's status line.
        s2 = Session(settings={"statusLine": {"type": "command", "command": "my-line.sh"}})
        self.assertIn("already have a status line", s2.cli("setup-statusline"))
        kept = json.loads((s2.home / ".claude" / "settings.json").read_text())
        self.assertEqual(kept["statusLine"]["command"], "my-line.sh")

    def test_status_line_without_limits(self):
        s = Session()
        out = subprocess.run([sys.executable, str(ROOT / "scripts" / "statusline.py")],
                             input=json.dumps({"model": {"display_name": "Sonnet 5.5"}}),
                             capture_output=True, text=True, encoding="utf-8", env=s.env(), timeout=20).stdout
        self.assertIn("Sonnet 5.5", out)
        self.assertIn("limits appear after the first reply", out)

    def test_right_sized_needs_a_meaningful_difference(self):
        s = Session()
        # Opus at medium is only ~1.1x lighter than the Opus-at-high reference: not right-sized, no thanks.
        _, stop = s.turn("Summarise these notes for the partner", "claude-opus-5-5", "medium")
        self.assertEqual(stop, {})
        self.assertFalse(s.ledger()[-1]["right_sized"])
        # Sonnet at medium is well over 1.5x lighter: right-sized and thanked.
        _, stop = s.turn("Summarise this memo for the partner", "claude-sonnet-5-5", "medium")
        self.assertTrue(s.ledger()[-1]["right_sized"])
        self.assertIn("Right-sized tasks in the last 7 days: 1.", stop["systemMessage"])
        self.assertIn("| 2 | 1 |", s.cli("report"))

    def test_use_case_tips_both_ways(self):
        # A Sonnet task on Fable at max: the tip names the task and recommends Sonnet.
        s = Session()
        s.turn("warm-up question about the deck", "claude-fable-5-2", "max")
        p = s.hook("UserPromptSubmit", prompt="Summarise this expert call transcript into key takeaways and quotes")
        self.assertIn("This looks like summarising an interview or expert call", p["systemMessage"])
        self.assertIn("Sonnet 5.5", p["systemMessage"])
        # A Haiku task on Opus at high: named, Haiku recommended.
        s2 = Session()
        s2.turn("warm-up question about the deck", "claude-opus-5-5", "high")
        p = s2.hook("UserPromptSubmit", prompt="Make this email to the client more formal and cut it to five lines")
        self.assertIn("This looks like polishing an email or message", p["systemMessage"])
        self.assertIn("Haiku 5.5", p["systemMessage"])
        # The task's use case is recorded (as an id, never the prompt text).
        s2.user("x"); s2.respond("claude-opus-5-5"); s2.hook("Stop", effort={"level": "high"})
        self.assertEqual(s2.ledger()[-1]["use_case"], "email-polish")

    def test_report_shows_cost_top_task_and_tasks(self):
        s = Session()
        s.turn("Build a market sizing for EU cold-chain logistics with three scenarios", "claude-opus-5-5", "high",
               inp=50000, out=8000)
        s.turn("Make this email to the client more formal", "claude-opus-5-5", "high")
        report = s.cli("report")
        self.assertIn("**Last 7 days:** 2 tasks", report)
        self.assertIn("at API list prices", report)
        self.assertIn("**Most expensive task:** market sizing, on Opus 5.5 @ high", report)
        self.assertIn("| market sizing | 1 | Opus 5.5 @ high | Opus 5.5 @ high |", report)
        self.assertIn("| polishing an email or message | 1 | Opus 5.5 @ high | Haiku 5.5 @ low |", report)
        self.assertIn("Firm comparison: not available yet", report)

    def test_firm_percentile_from_published_benchmark(self):
        # Five people export; the tool builds the benchmark; a report places this person on it.
        tmp = Path(tempfile.mkdtemp())
        files = []
        for i, weekly in enumerate([1e6, 2e6, 4e6, 8e6, 16e6]):
            f = tmp / f"person{i}.csv"
            f.write_text("date,model,input,output,cache_write,cache_read,cost\n"
                         f"{time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime())},m,{int(weekly)},0,0,0,{weekly / 1e6}\n")
            files.append(str(f))
        out = tmp / "bench.json"
        tool = Path(__file__).resolve().parents[1] / "tools" / "build_benchmarks.py"
        res = subprocess.run([sys.executable, str(tool), *files, "-o", str(out)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(res.returncode, 0, res.stderr)
        bench = json.loads(out.read_text())
        self.assertEqual(bench["people"], 5)
        too_few = subprocess.run([sys.executable, str(tool), *files[:3], "-o", str(tmp / "x.json")],
                                 capture_output=True, text=True, encoding="utf-8")
        self.assertNotEqual(too_few.returncode, 0)  # never publish from fewer than 5 people

        s = Session()
        override = Path(s.tmp.name) / "org.json"
        override.write_text(json.dumps({"benchmarks": {"source": str(out)}}))
        env = s.env()
        env["TOKEN_STEWARD_CONFIG"] = str(override)
        s.env = lambda: env
        s.turn("Summarise these notes for the partner", "claude-sonnet-5-5", "medium", inp=6_000_000, cr=0, out=0)
        report = s.cli("report")
        self.assertIn("percentile of token use at the firm (5 people, last 7 days)", report)

    def test_percentile_maths(self):
        from steward import benchmarks
        bp = {"10": 10, "50": 50, "90": 90}
        self.assertAlmostEqual(benchmarks.percentile(30, bp), 30)
        self.assertEqual(benchmarks.percentile(5, bp), "below")
        self.assertEqual(benchmarks.percentile(95, bp), "above")
        self.assertEqual(benchmarks.ordinal(72), "72nd")
        self.assertEqual(benchmarks.ordinal(11), "11th")

    def test_export_writes_its_own_file(self):
        s = Session()
        s.turn("Summarise these notes for the partner", "claude-sonnet-5-5", "medium")
        out = Path(s.tmp.name) / "usage.csv"
        msg = s.cli("export", "--out", str(out))
        self.assertIn("Saved", msg)
        self.assertIn("use_case", out.read_text().splitlines()[0])

    def test_own_commands_are_not_measured(self):
        s = Session()
        # /token-steward:* commands run on Haiku to show a result; they must not count as the person's work.
        p, stop = s.turn("/token-steward:setup-statusline", "claude-haiku-5-5", "medium")
        self.assertEqual((p, stop), ({}, {}))
        self.assertEqual(s.ledger(), [])
        # The next real task is measured as usual.
        s.turn("Summarise these notes for the partner", "claude-sonnet-5-5", "medium")
        self.assertEqual(len(s.ledger()), 1)

    def test_token_breakdown(self):
        from steward import usage
        self.assertEqual(usage.breakdown_text({"cache_read": 52000, "input": 12000, "cache_write": 2000, "output": 2000}),
                         "68k tokens (52k cached context, 14k new input, 2k output)")
        s = Session()
        _, stop = s.turn("Summarise these notes for the partner", "claude-sonnet-5-5", "medium",
                         inp=12000, cw=2000, cr=52000, out=2000)
        self.assertIn("68k tokens (52k cached context, 14k new input, 2k output)", stop["systemMessage"])
        report = s.cli("report")
        self.assertIn("1 task, 68k tokens (52k cached context, 14k new input, 2k output)", report)

    def test_legacy_own_command_rows_are_ignored(self):
        from steward.report import drop_legacy_own_commands
        rows = [
            {"session": "a", "tier": 3, "right_sized": False},
            {"session": "a", "tier": 1},                       # old row: Haiku in an Opus session -> dropped
            {"session": "b", "tier": 1},                       # old row, Haiku-only session -> kept
            {"session": "a", "tier": 1, "right_sized": True},  # current row -> always kept
        ]
        kept = drop_legacy_own_commands(rows)
        self.assertEqual(len(kept), 3)
        self.assertNotIn({"session": "a", "tier": 1}, kept)

    def test_doctor_and_forget(self):
        s = Session()
        s.turn("Summarise these notes for the partner", "claude-sonnet-5-5", "medium")
        report = s.cli("doctor")
        self.assertIn("All good", report)
        self.assertIn("Usage recorded", report)
        self.assertIn("Do nothing", s.cli("forget").replace("Run again with --yes", "Do nothing"))
        self.assertTrue((s.data / "ledger.jsonl").exists())  # not deleted without --yes
        self.assertIn("Deleted your Token Steward data", s.cli("forget", "--yes"))
        self.assertFalse((s.data / "ledger.jsonl").exists())
        self.assertIn("no completed tasks", s.cli("report"))

    def test_bad_pattern_in_firm_config_is_skipped_not_fatal(self):
        s = Session()
        override = Path(s.tmp.name) / "org.json"
        override.write_text(json.dumps({"use_cases": {"list": [
            {"id": "broken", "name": "broken", "tier": 1, "effort": "low", "pattern": "(unclosed"},
            {"id": "email-polish", "name": "polishing an email or message", "tier": 1, "effort": "low",
             "pattern": "\\b(email)\\b.*\\b(formal)\\b"}]}}))
        env = s.env()
        env["TOKEN_STEWARD_CONFIG"] = str(override)
        s.env = lambda: env
        s.turn("warm-up question about the deck", "claude-opus-5-5", "high")
        p = s.hook("UserPromptSubmit", prompt="Make this email to the client more formal")
        self.assertIn("polishing an email or message", p["systemMessage"])  # tips still work
        doctor = s.cli("doctor")
        self.assertIn("PROBLEM", doctor)
        self.assertIn("broken", doctor)

    def test_zero_cost_reads_as_zero(self):
        from steward import pricing
        self.assertEqual(pricing.fmt_money(config.load_config(), 0), "$0.00")

    def test_versions_agree(self):
        from steward import __version__
        plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]
        ext = json.loads((ROOT.parents[1] / "extension" / "manifest.json").read_text())["version"]
        self.assertEqual(len({plugin, ext, __version__}), 1, (plugin, ext, __version__))

    def test_report_survives_a_legacy_console_encoding(self):
        # Windows pipes may default to cp1252, which has no "≈" or "│".
        s = Session()
        s.turn("Summarise these notes for the partner", "claude-sonnet-5-5", "medium")
        env = dict(s.env(), PYTHONIOENCODING="cp1252")
        res = subprocess.run([sys.executable, str(CLI), "report"], capture_output=True, env=env, timeout=20)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("\u2248", res.stdout.decode("utf-8"))

    def test_tips_every_time(self):
        s = Session()
        s.turn("warm-up question about the deck", "claude-opus-5-5", "high")
        light = "Rephrase this email to the client so it sounds more formal"
        shown = sum("systemMessage" in s.turn(light, "claude-opus-5-5", "high")[0] for _ in range(4))
        self.assertEqual(shown, 1)  # spaced out by default
        self.assertIn("every time", s.cli("every-tip", "on"))
        shown = sum("systemMessage" in s.turn(light, "claude-opus-5-5", "high")[0] for _ in range(6))
        self.assertEqual(shown, 6)  # every time, past the per-session cap and the back-off
        self.assertIn("normal spacing", s.cli("every-tip", "off"))
        # A firm can keep tips rationed for everyone.
        override = Path(s.tmp.name) / "org.json"
        override.write_text(json.dumps({"nudge": {"allow_every_tip": False}}))
        env = dict(s.env(), TOKEN_STEWARD_CONFIG=str(override))
        res = subprocess.run([sys.executable, str(CLI), "every-tip", "on"], capture_output=True, text=True,
                             encoding="utf-8", env=env, timeout=20)
        self.assertIn("can't be changed", res.stdout)

    def test_fails_open_on_garbage(self):
        s = Session()
        res = subprocess.run([sys.executable, str(CLI), "hook", "stop"], input="not json",
                             capture_output=True, text=True, encoding="utf-8", env={**s.env(), "TOKEN_STEWARD_DEBUG": ""})
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stdout, "")

    def test_no_prompt_text_persisted(self):
        s = Session()
        secret = "Project Falcon acquisition target Contoso"
        s.turn(f"Rephrase: {secret}", "claude-opus-5-5", "high")
        for f in s.data.rglob("*"):
            if f.is_file():
                self.assertNotIn("Falcon", f.read_text())


class LiveModRulesTest(unittest.TestCase):
    def test_live_rules_match_defaults(self):
        """The while-typing mod must use the same rules as the plugin: regenerate with tools/build_live_rules.py."""
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, str(root / "tools" / "build_live_rules.py"), tmp],
                           check=True, capture_output=True, timeout=20)
            fresh = (Path(tmp) / "rules.ts").read_text(encoding="utf-8")
        current = (root / "plugins" / "token-steward-live" / "hooks" / "rules.ts").read_text(encoding="utf-8")
        self.assertEqual(fresh, current, "run: python3 tools/build_live_rules.py")


if __name__ == "__main__":
    unittest.main()
