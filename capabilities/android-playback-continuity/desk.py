"""Local playback desk. No network listener or direct ADB calls."""
import json
import queue
import subprocess
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk

CLI = Path(__file__).with_name("playback.mjs")
MODES = {"Floating video": "pip", "Audio only": "hidden", "Screen off": "screen-off"}
BG, PANEL, TEXT, MUTED, ACCENT = "#101820", "#1B2834", "#F2F6FA", "#A9B9C9", "#9DE3CD"


def run_cli(args):
    result = subprocess.run(["node", str(CLI), *args], capture_output=True,
                            text=True, timeout=75, check=False)
    payload = json.loads(result.stdout)
    if not isinstance(payload, dict):
        raise ValueError("Unexpected controller response")
    return payload


def transition_args(serial, mode, pip, background, version, official):
    if not serial or not version or not official:
        raise ValueError("Observe the selected phone and confirm its official app first.")
    return ["transition", "--serial", serial, "--mode", mode, "--pip", pip,
            "--background", background, "--expected-version", version,
            "--official-app-confirmed", "--apply"]


class PlaybackDesk:
    def __init__(self, root, runner=run_cli):
        self.root, self.runner = root, runner
        self.pending = queue.Queue()
        self.observation = self.transition = None
        self.bound_serial = None
        self.last_serial = ""
        self.observed_version = None
        self.revision = 0
        self.ready_mode = False
        self.busy = self.uncertain = False
        self.serial, self.mode = tk.StringVar(), tk.StringVar(value="Floating video")
        self.pip, self.background = tk.StringVar(value="unknown"), tk.StringVar(value="unknown")
        self.official, self.attested = tk.BooleanVar(), tk.BooleanVar()
        self.status = tk.StringVar(value="Connect an authorized Android device to begin.")
        self.summary = tk.StringVar(value="No observation yet")
        root.title("Playback Desk | Automation")
        root.configure(bg=BG)
        root.geometry("640x680")
        root.minsize(570, 640)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("TFrame", background=BG)
        style.configure("TLabel", background=BG, foreground=TEXT, font=("TkDefaultFont", 11))
        style.configure("TButton", padding=9, font=("TkDefaultFont", 10))
        style.configure("Accent.TButton", background=ACCENT, foreground=BG, font=("TkDefaultFont", 10, "bold"))
        style.map("Accent.TButton", background=[("active", "#C4F4E5"), ("disabled", PANEL)], foreground=[("disabled", MUTED)])
        style.configure("TRadiobutton", background=BG, foreground=TEXT)
        style.map("TRadiobutton", background=[("active", PANEL)])
        style.configure("TCheckbutton", background=BG, foreground=TEXT)
        style.map("TCheckbutton", background=[("active", PANEL)])
        frame = ttk.Frame(root, padding=24)
        frame.pack(fill="both", expand=True)
        tk.Label(frame, text="PLAYBACK / ANDROID", bg=BG, fg=ACCENT,
                 font=("TkDefaultFont", 10, "bold")).pack(anchor="w")
        tk.Label(frame, text="Playback Desk", bg=BG, fg=TEXT,
                 font=("TkDefaultFont", 25, "bold")).pack(anchor="w", pady=(4, 0))
        tk.Label(frame, text="Keep listening. Choose how much of the player stays visible.",
                 bg=BG, fg=MUTED, wraplength=490, justify="left").pack(anchor="w", pady=(4, 16))
        ttk.Label(frame, text="Authorized device serial (adb devices)").pack(anchor="w")
        row = ttk.Frame(frame)
        row.pack(fill="x", pady=(5, 10))
        ttk.Entry(row, textvariable=self.serial).pack(side="left", fill="x", expand=True)
        self.observe_button = ttk.Button(row, text="Observe", command=self.observe)
        self.observe_button.pack(side="left", padx=(8, 0))
        ttk.Label(frame, textvariable=self.summary).pack(anchor="w", pady=(0, 12))
        ttk.Label(frame, text="Playback mode").pack(anchor="w")
        mode_row = ttk.Frame(frame)
        mode_row.pack(fill="x", pady=(5, 12))
        for label in MODES:
            ttk.Radiobutton(mode_row, text=label, variable=self.mode, value=label).pack(
                side="left", fill="x", expand=True)
        tk.Label(frame, text="Screen off means display asleep, not phone powered down.",
                 bg=BG, fg=MUTED, wraplength=490, justify="left").pack(anchor="w", pady=(0, 8))
        for label, var in (("Picture-in-picture availability", self.pip),
                           ("Background playback availability", self.background)):
            line = ttk.Frame(frame)
            line.pack(fill="x", pady=3)
            ttk.Label(line, text=label).pack(side="left")
            ttk.Combobox(line, textvariable=var, values=("unknown", "enabled", "disabled"),
                         state="readonly", width=12).pack(side="right")
        ttk.Checkbutton(frame, variable=self.official,
                        text="I confirmed the official YouTube app on this phone").pack(anchor="w", pady=10)
        controls = ttk.Frame(frame)
        controls.pack(fill="x")
        self.plan_button = ttk.Button(controls, text="Check readiness", command=self.plan)
        self.plan_button.pack(side="left")
        self.apply_button = ttk.Button(controls, text="Apply mode", style="Accent.TButton", command=self.apply)
        self.apply_button.pack(side="left", padx=8)
        self.verify_button = ttk.Button(controls, text="Verify playback", command=self.verify)
        self.verify_button.pack(side="left")
        ttk.Checkbutton(frame, variable=self.attested,
                        text="I saw the requested mode and heard continuing audio").pack(anchor="w", pady=10)
        self.message = tk.Label(frame, textvariable=self.status, bg=PANEL, fg=TEXT,
                                anchor="w", justify="left", wraplength=480, padx=14, pady=14)
        self.message.pack(fill="both", expand=True)
        self.serial.trace_add("write", self.device_changed)
        for var in (self.mode, self.pip, self.background, self.official):
            var.trace_add("write", self.invalidate)
        self.attested.trace_add("write", lambda *_: self.refresh())
        self.refresh()
        root.after(70, self.poll)

    def device_changed(self, *_):
        serial = self.serial.get().strip()
        if serial != self.last_serial:
            self.last_serial = serial
            self.observed_version = None
            self.reset_capabilities()
        self.invalidate()

    def reset_capabilities(self):
        self.official.set(False)
        self.pip.set("unknown")
        self.background.set("unknown")

    def invalidate(self, *_):
        self.revision += 1
        self.ready_mode = False
        self.transition = None
        self.attested.set(False)
        if self.serial.get().strip() != self.bound_serial:
            self.observation = None
            self.summary.set("No observation for selected device")
        self.refresh()

    def refresh(self):
        ready = not self.busy
        for button in (self.observe_button, self.plan_button):
            button.configure(state="normal" if ready else "disabled")
        usable = (ready and self.ready_mode and self.observation and self.observation.get("version")
                  and self.official.get() and not self.uncertain)
        self.apply_button.configure(state="normal" if usable else "disabled")
        self.verify_button.configure(state="normal" if ready and (self.transition or (self.observation and not self.uncertain)) and self.attested.get() else "disabled")

    def submit(self, work, done):
        if self.busy:
            return
        self.busy = True
        self.status.set("Checking controller response…")
        self.refresh()
        def worker():
            try:
                self.pending.put((done, work(), None))
            except (OSError, ValueError, subprocess.SubprocessError):
                self.pending.put((done, None, "Controller unavailable or response invalid. Observe before retrying."))
        threading.Thread(target=worker, daemon=True).start()

    def poll(self):
        try:
            done, data, error = self.pending.get_nowait()
        except queue.Empty:
            pass
        else:
            self.busy = False
            if error:
                self.status.set(error)
            else:
                done(data)
            self.refresh()
        self.root.after(70, self.poll)

    def observe(self):
        serial = self.serial.get().strip()
        self.transition = None
        self.attested.set(False)
        self.observation = None
        self.ready_mode = False
        self.uncertain = True
        def done(data):
            if serial != self.serial.get().strip():
                self.status.set("Device selection changed; observe again.")
                return
            if data.get("schema") == "automation.android-playback-observation/v1":
                self.bound_serial = serial
                version = data.get("version")
                if not version or version != self.observed_version:
                    self.reset_capabilities()
                self.observed_version = version
                self.observation = data
                self.uncertain = False
                self.summary.set(f"App {data.get('version') or 'unknown'}  |  {data.get('state', 'UNKNOWN')}")
                self.status.set("Observation received. Confirm availability, apply a mode, or perform a manual transition on the phone and verify.")
            else:
                self.status.set(data.get("reason", "Observation unavailable"))
        self.submit(lambda: self.runner(["observe", "--serial", serial]), done)

    def plan(self):
        args = ["plan", "--mode", MODES[self.mode.get()], "--pip", self.pip.get(),
                "--background", self.background.get()]
        revision = self.revision
        self.ready_mode = False
        def done(data):
            if revision != self.revision:
                self.status.set("Selection changed; check readiness again.")
                return
            self.ready_mode = data.get("status") == "READY"
            self.status.set(data.get("next", data.get("reason", "Readiness unknown")))
        self.submit(lambda: self.runner(args), done)

    def apply(self):
        serial, mode = self.serial.get().strip(), MODES[self.mode.get()]
        if not self.observation or serial != self.bound_serial or self.uncertain or not self.ready_mode:
            return
        args = transition_args(serial, mode, self.pip.get(), self.background.get(),
                               self.observation.get("version"), self.official.get())
        revision = self.revision
        self.ready_mode = False
        self.transition = None
        self.attested.set(False)
        self.uncertain = True
        def done(data):
            same = revision == self.revision and serial == self.serial.get().strip() and mode == MODES[self.mode.get()]
            if same and data.get("status") == "TRANSITION_REQUESTED":
                self.transition = data
            elif same and data.get("status") == "REPROBE_REQUIRED":
                self.observed_version = None
                self.reset_capabilities()
            elif same and data.get("status") in {"USER_TRANSITION_REQUIRED", "CONFIGURATION_REQUIRED"}:
                self.uncertain = False
            self.status.set(data.get("next", data.get("reason", data.get("status", "Outcome unknown"))))
        self.submit(lambda: self.runner(args), done)

    def verify(self):
        record, mode = self.transition, MODES[self.mode.get()]
        before, serial = self.observation, self.serial.get().strip()
        revision = self.revision
        if not self.attested.get() or (not record and (not before or self.uncertain)):
            return
        def work():
            with tempfile.TemporaryDirectory() as folder:
                args = ["verify", "--mode", mode, "--visual", mode]
                if record:
                    path = Path(folder) / "transition.json"
                    path.write_text(json.dumps(record), encoding="utf-8")
                    return self.runner([*args, "--transition-file", str(path)])
                after = self.runner(["observe", "--serial", serial])
                first, last = Path(folder) / "before.json", Path(folder) / "after.json"
                first.write_text(json.dumps(before), encoding="utf-8")
                last.write_text(json.dumps(after), encoding="utf-8")
                return self.runner([*args, "--before", str(first), "--after", str(last)])
        def done(data):
            if revision != self.revision or serial != self.serial.get().strip() or mode != MODES[self.mode.get()]:
                self.status.set("Selection changed; observe again.")
                return
            self.status.set("Playback corroborated by your observation." if
                            data.get("status") == "USER_OBSERVED_CONTINUITY" else
                            f"Not verified: {data.get('status', 'UNKNOWN')}. Observe again.")
        self.submit(work, done)


if __name__ == "__main__":
    root = tk.Tk()
    PlaybackDesk(root)
    root.mainloop()
