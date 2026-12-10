#!/usr/bin/env python3
"""Token Steward entry point.

  token_steward.py hook <session-start|user-prompt-submit|stop>   (reads hook JSON on stdin)
  token_steward.py report [--calibration]
  token_steward.py export [--out FILE]
  token_steward.py snooze [hours|off]
  token_steward.py setup-statusline
  token_steward.py every-tip on|off
  token_steward.py doctor
  token_steward.py forget --yes

Hook mode always exits 0 and prints nothing on error: a guardrail must never break a session.
Set TOKEN_STEWARD_DEBUG=1 to see errors on stderr.
"""

import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from steward import config, hooks, report, store  # noqa: E402

HANDLERS = {
    "session-start": hooks.on_session_start,
    "user-prompt-submit": hooks.on_user_prompt_submit,
    "stop": hooks.on_stop,
}


def run_hook(event):
    try:
        raw = sys.stdin.read()
        inp = json.loads(raw) if raw.strip() else {}
        out = HANDLERS[event](config.load_config(), inp)
        if out:
            sys.stdout.write(json.dumps(out))
    except Exception as exc:  # fail open
        if os.environ.get("TOKEN_STEWARD_DEBUG"):
            import traceback
            traceback.print_exc()
            print(f"token-steward: {exc}", file=sys.stderr)
    return 0


def run_every_tip(arg):
    cfg = config.load_config()
    if not cfg["nudge"].get("allow_every_tip", True):
        print("Your firm keeps Token Steward tips spaced out, so this can't be changed.")
        return 0
    prefs = store.load_prefs()
    prefs["every_tip"] = arg == "on"
    store.save_prefs(prefs)
    if prefs["every_tip"]:
        print("Token Steward will now show a tip every time one applies, with no spacing or per-session "
              "limit. Turn it back to normal with /token-steward:tips-spaced")
    else:
        print("Token Steward tips are back to normal spacing: a few per session, a few messages apart.")
    return 0


def run_snooze(arg):
    prefs = store.load_prefs()
    if arg in ("off", "resume", "0"):
        prefs["snooze_until"] = 0
        store.save_prefs(prefs)
        print("Token Steward tips are back on.")
        return 0
    try:
        hours = float(arg) if arg else 4.0
    except ValueError:
        hours = 4.0
    hours = min(max(hours, 0.25), 24 * 7)
    prefs["snooze_until"] = time.time() + hours * 3600
    store.save_prefs(prefs)
    until = time.strftime("%a %H:%M", time.localtime(prefs["snooze_until"]))
    print(f"Token Steward tips paused until {until}. Usage is still recorded so your savings stay "
          f"accurate. Resume early with /token-steward:resume")
    return 0


def _statusline_command(python, script, platform=None):
    """A status line command for this machine, using the Python that is running this setup.

    No shell operators: Windows may run it in PowerShell 5.1 and other systems in sh. On Windows,
    forward-slash paths without spaces run as-is in both PowerShell and Git Bash; a path with
    spaces needs PowerShell's call operator.
    """
    platform = platform or sys.platform
    if platform.startswith("win"):
        python, script = python.replace("\\", "/"), script.replace("\\", "/")
        if " " not in python and " " not in script:
            return f"{python} {script}"
        return f'& "{python}" "{script}"'
    return f'"{python}" "{script}"'


def run_doctor():
    """A self-check for people and IT support: is Token Steward able to work on this machine?"""
    import platform
    from pathlib import Path
    from steward import __version__, store as st, usage

    cfg = config.load_config()
    ok = True
    lines = ["# Token Steward check", ""]

    def row(name, value, good=True):
        nonlocal ok
        ok = ok and good
        lines.append(f"- {'OK' if good else 'PROBLEM'} · **{name}:** {value}")

    row("Version", __version__)
    py_ok = sys.version_info >= (3, 8)
    row("Python", f"{platform.python_version()} at {sys.executable}", py_ok)
    if "WindowsApps" in sys.executable:
        row("Python install", "this is the Microsoft Store Python; make sure it is the full app, not the "
                              "placeholder that only opens the Store", True)
    row("System", f"{platform.system()} {platform.release()}")
    try:
        folder = config.data_dir()
        probe = folder / ".write-test"
        probe.write_text("ok")
        probe.unlink()
        row("Data folder", str(folder))
    except OSError as exc:
        row("Data folder", f"not writable: {exc}", False)
    override = os.environ.get("TOKEN_STEWARD_CONFIG")
    row("Firm config", override or "none (using defaults)")
    for problem in config.CONFIG_PROBLEMS:
        row("Config problem", problem, False)
    row("Rules", f"{len(cfg['classifier']['signals'])} signals, "
                 f"{len((cfg.get('use_cases') or {}).get('list', []))} named tasks, framing: {usage.framing(cfg)}")
    limits = usage.read_limits()
    if limits:
        row("Status line", "on, reporting plan limits")
    else:
        config_dir = Path(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude"))
        try:
            settings = json.loads((config_dir / "settings.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            settings = {}
        configured = "token-steward" in json.dumps(settings.get("statusLine", ""))
        row("Status line", "set up; limits appear after the next reply (Pro, Max and Ultra plans)" if configured
            else "not set up; run /token-steward:setup-statusline to show session and weekly limits")
    rows = st.read_ledger_tail()
    if rows:
        last = time.strftime("%a %d %b %H:%M", time.localtime(rows[-1]["ts"]))
        row("Usage recorded", f"yes, most recently {last}")
    else:
        row("Usage recorded", "nothing yet; it appears after your first completed request")
    if st.is_snoozed():
        row("Tips", "paused (run /token-steward:resume to turn them back on)")
    lines += ["", "All good: Token Steward can work on this machine." if ok else
              "Something needs fixing; see the PROBLEM lines above."]
    print("\n".join(lines))
    return 0


def run_forget(argv):
    if "--yes" not in argv:
        print("This deletes all Token Steward usage history, totals and settings on this machine. "
              "Run again with --yes to confirm.")
        return 0
    from steward import store as st
    removed = st.forget_everything()
    print("Deleted your Token Steward data on this machine" + (f" ({', '.join(removed)})." if removed else
          ". There was nothing to delete.") + " Tips and measurement start afresh from your next request.")
    return 0


def run_setup_statusline():
    """Copy the status line script to a stable place and switch it on in user settings.

    Never replaces a status line someone already has: it says how to combine them instead.
    """
    import shutil
    from pathlib import Path

    config_dir = Path(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude"))
    target = config_dir / "token-steward" / "statusline.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(os.path.join(os.path.dirname(os.path.abspath(__file__)), "statusline.py"), target)
    command = _statusline_command(sys.executable, str(target))

    settings_path = config_dir / "settings.json"
    try:
        settings = json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.exists() else {}
    except ValueError:
        print(f"Your settings file ({settings_path}) isn't valid JSON, so I left it alone. Fix it, then run "
              f"this again, or add this yourself:\n\n\"statusLine\": {{\"type\": \"command\", \"command\": {json.dumps(command)}}}")
        return 0
    existing = settings.get("statusLine")
    if existing and "token-steward" not in json.dumps(existing):
        print("You already have a status line, so I didn't replace it. To show your session and weekly "
              f"limits in Token Steward's tips, have your status line script also pipe its input to:\n\n  {command}")
        return 0
    settings["statusLine"] = {"type": "command", "command": command}
    tmp = settings_path.with_suffix(".json.token-steward-tmp")
    tmp.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, settings_path)
    print("Done. The Token Steward status line is on: under the message box you'll see your model and, after "
          "the first reply, how much of your session and weekly limits you've used. Tips and thank-yous will "
          "quote those numbers too. (Plan limits are reported on Pro, Max and Ultra plans. Cloud sessions "
          "don't read your personal settings, so they won't show it.)")
    return 0


def _utf8_output():
    """Windows may encode piped output with a legacy code page that has no "≈" or "│"; use UTF-8."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


def main(argv):
    _utf8_output()
    # Slash commands pass the hooks' data folder explicitly, so both read and write the same place.
    if "--data-dir" in argv:
        i = argv.index("--data-dir")
        value = argv[i + 1] if i + 1 < len(argv) else ""
        argv = argv[:i] + argv[i + 2:]
        if value and "${" not in value:
            os.environ["TOKEN_STEWARD_DATA_DIR"] = value
    if len(argv) >= 2 and argv[0] == "hook" and argv[1] in HANDLERS:
        return run_hook(argv[1])
    cfg = config.load_config()
    if argv and argv[0] == "report":
        print(report.calibration_report(cfg) if "--calibration" in argv else report.savings_report(cfg))
        return 0
    if argv and argv[0] == "export":
        csv_text = report.export_csv()
        if "--out" in argv:
            # Write the file ourselves: shell redirection and && differ between sh and PowerShell.
            i = argv.index("--out")
            out = os.path.abspath(argv[i + 1] if i + 1 < len(argv) else "token-steward-usage.csv")
            with open(out, "w", encoding="utf-8", newline="") as fh:
                fh.write(csv_text)
            print(f"Saved {out}")
        else:
            sys.stdout.write(csv_text)
        return 0
    if argv and argv[0] == "doctor":
        return run_doctor()
    if argv and argv[0] == "forget":
        return run_forget(argv)
    if argv and argv[0] == "setup-statusline":
        return run_setup_statusline()
    if argv and argv[0] == "every-tip":
        return run_every_tip(argv[1] if len(argv) > 1 else "on")
    if argv and argv[0] == "snooze":
        return run_snooze(argv[1] if len(argv) > 1 else "")
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
