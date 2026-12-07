"""Capability admission in the existing root unittest/CI suite."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CAP = Path(__file__).resolve().parents[1] / "capabilities" / "android-playback-continuity"
NODE = shutil.which("node")
FAKE = """#!/usr/bin/env python3
import os, pathlib, sys
args = sys.argv[3:]
marker = pathlib.Path(os.environ["FAKE_MARKER"])
if args == ["shell", "dumpsys", "package", "com.google.android.youtube"]:
    print(" versionName=19.0")
elif args == ["shell", "dumpsys", "media_session"]:
    if marker.exists() and os.environ.get("FAKE_FAIL_AFTER") == "1":
        sys.exit(1)
    print("  Session A")
    print("    package=com.google.android.youtube")
    print("    active=true")
    print("    state=PlaybackState {state=PLAYING(3), position=%s, buffered position=0}" % (6000 if marker.exists() else 1000))
elif args == ["shell", "dumpsys", "activity", "activities"]:
    print("topResumedActivity=ActivityRecord{xyz u0 com.google.android.youtube/.MainActivity t2}")
elif args[:3] == ["shell", "input", "keyevent"]:
    marker.write_text(args[3])
else:
    sys.exit(2)
"""


@unittest.skipUnless(NODE, "Node not installed")
class PlaybackContinuityTests(unittest.TestCase):
    def test_committed_core_suite(self):
        proc = subprocess.run([NODE, "--test", str(CAP / "tests/core.test.mjs")],
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_cli_requires_official_confirmation(self):
        proc = subprocess.run([NODE, str(CAP / "playback.mjs"), "open", "--serial", "synthetic",
                               "--video", "dQw4w9WgXcQ", "--apply"],
                              capture_output=True, text=True, timeout=10)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("official-app-confirmed", json.loads(proc.stdout)["reason"])

    @unittest.skipUnless(os.name == "posix", "POSIX synthetic ADB transport")
    def test_transition_and_unknown_effect(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            fake = path / "adb"
            fake.write_text(FAKE, encoding="utf-8")
            fake.chmod(0o700)
            marker = path / "effect"
            env = dict(os.environ, PATH=str(path) + os.pathsep + os.environ["PATH"],
                       FAKE_MARKER=str(marker))
            base = [NODE, str(CAP / "playback.mjs")]
            args = ["transition", "--serial", "synthetic", "--mode", "screen-off",
                    "--background", "enabled", "--expected-version", "19.0",
                    "--official-app-confirmed", "--apply"]
            def call(extra, environment=env):
                proc = subprocess.run(base + extra, env=environment,
                                      capture_output=True, text=True, timeout=25)
                return proc.returncode, json.loads(proc.stdout)
            code, data = call(args)
            self.assertEqual(code, 0, data)
            self.assertEqual(marker.read_text(), "KEYCODE_SLEEP")
            self.assertEqual(data["assessment"]["status"], "UNVERIFIED")
            record = path / "transition.json"
            record.write_text(json.dumps(data), encoding="utf-8")
            code, verified = call(["verify", "--mode", "screen-off", "--transition-file",
                                   str(record), "--visual", "screen-off"])
            self.assertEqual(code, 0, verified)
            self.assertEqual(verified["status"], "USER_OBSERVED_CONTINUITY")
            marker.unlink()
            code, uncertain = call(args, dict(env, FAKE_FAIL_AFTER="1"))
            self.assertEqual(code, 3, uncertain)
            self.assertEqual(uncertain["status"], "TRANSITION_EFFECT_UNKNOWN")
            self.assertEqual(marker.read_text(), "KEYCODE_SLEEP")

    def test_ui_syntax(self):
        compile((CAP / "desk.py").read_text(encoding="utf-8"), str(CAP / "desk.py"), "exec")

    @unittest.skipUnless(shutil.which("xvfb-run"), "Xvfb display not available")
    def test_ui_smoke(self):
        try:
            import tkinter  # noqa: F401
        except ImportError:
            self.skipTest("Tk unavailable")
        code = """import sys, time, tkinter as tk
sys.path.insert(0, sys.argv[1])
from desk import PlaybackDesk, transition_args
root = tk.Tk()
desk = PlaybackDesk(root, runner=lambda args: {})
root.update()
assert desk.apply_button.instate(["disabled"])
desk.serial.set("first")
desk.bound_serial = "first"
desk.observation = {"version": "19.0"}
desk.official.set(True)
desk.pip.set("enabled")
desk.refresh()
assert desk.apply_button.instate(["disabled"])
desk.ready_mode = True
desk.refresh()
assert desk.apply_button.instate(["!disabled"])
desk.serial.set("second")
assert not desk.official.get() and desk.pip.get() == "unknown"
assert desk.apply_button.instate(["disabled"])
assert "--official-app-confirmed" in transition_args("second", "pip", "enabled", "unknown", "19.0", True)
version = ["19.0"]
desk.runner = lambda args: {"schema": "automation.android-playback-observation/v1",
                            "version": version[0], "state": "PLAYING"}
def observe():
    desk.observe()
    deadline = time.monotonic() + 3
    while desk.busy and time.monotonic() < deadline:
        root.update()
        time.sleep(0.01)
    assert not desk.busy
observe()
desk.official.set(True)
desk.pip.set("enabled")
desk.background.set("enabled")
observe()
assert desk.pip.get() == "enabled" and desk.official.get()
version[0] = "20.0"
observe()
assert desk.pip.get() == desk.background.get() == "unknown"
assert not desk.official.get() and desk.apply_button.instate(["disabled"])
root.update()
root.destroy()
"""
        proc = subprocess.run(["xvfb-run", "-a", sys.executable, "-c", code, str(CAP)],
                              capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
