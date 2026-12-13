"""Fishing-only Tkinter control panel and global hotkeys.

Copyright (c) 2026 Daniel John Basilan (@iSkaDoodle) — https://github.com/iSkaDoodle
"""
from __future__ import annotations

import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import simpledialog, ttk

import cv2
import keyboard

from calibration import select
from config import DEFAULT, load, save, validate
from discord_webhook import DiscordWebhook
from engine import Runner
from vision import blocking_overlay, observe_fishing
from window import Grabber, focused, roblox_client


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Link Start Fishing v1.0.0 — by iSkaDoodle")
        self.geometry("620x860")
        self.minsize(600, 760)
        self.cfg = load()
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.notifier = DiscordWebhook(self.cfg["webhook_url"],
                                       lambda message: self.events.put(("notification", message)))
        self.stop_event = threading.Event()
        self.worker: threading.Thread | None = None
        self.runner: Runner | None = None
        self.pending_start: str | None = None
        self._closing = False
        self.state = tk.StringVar(value="idle")
        self.status = tk.StringVar(value="Calibrate, then run Screen Check.")
        self.stats = tk.StringVar(value="Catches 0 | Attempts 0 | Failures 0")
        self.variables: dict[str, tk.Variable] = {}
        self._build()
        self.attributes("-topmost", self.cfg["topmost"])
        self._bind_hotkeys()
        self.after(50, self._drain)
        self.protocol("WM_DELETE_WINDOW", self.close)

    def _build(self) -> None:
        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Link Start Fishing", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(body, text="F7 start  •  F8 stop  •  F9 Screen Check").pack(anchor="w", pady=(2, 10))
        buttons = ttk.Frame(body)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Start (F7)", command=self.start).pack(side="left", padx=(0, 5))
        ttk.Button(buttons, text="Stop (F8)", command=self.stop).pack(side="left", padx=(0, 5))
        ttk.Button(buttons, text="Screen Check (F9)", command=self.screen_check).pack(side="left")
        ttk.Label(body, textvariable=self.state, font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(10, 2))
        ttk.Label(body, textvariable=self.status, wraplength=500).pack(anchor="w")
        ttk.Label(body, textvariable=self.stats).pack(anchor="w", pady=(6, 10))

        settings = ttk.LabelFrame(body, text="Settings", padding=8)
        settings.pack(fill="x")
        fields = (
            ("rod_key", "Rod hotbar digit"),
            ("cast_settle_s", "Initial cast delay (s)"),
            ("bite_timeout_s", "Bite timeout (s)"),
            ("reel_timeout_s", "Reel timeout (s)"),
            ("retry_settle_s", "Retry delay (s)"),
            ("max_consecutive_failures", "Max consecutive failures"),
            ("fish_tolerance_px", "Steering margin (px)"),
            ("fish_deadband_px", "Center deadband (px)"),
            ("fish_kp", "Proportional gain"),
            ("fish_kd", "Catch bar damping"),
            ("fish_kf", "Fish lead"),
            ("reel_end_debounce_s", "Reel end debounce (s)"),
            ("webhook_url", "Discord webhook URL"),
        )
        for row, (key, label) in enumerate(fields):
            ttk.Label(settings, text=label).grid(row=row, column=0, sticky="w", pady=2)
            variable = tk.StringVar(value=str(self.cfg[key]))
            self.variables[key] = variable
            ttk.Entry(settings, textvariable=variable, width=28 if key == "webhook_url" else 16,
                      show="*" if key == "webhook_url" else "").grid(row=row, column=1, sticky="w", padx=8, pady=2)
        settings.columnconfigure(0, weight=1)
        for row, (key, label) in enumerate((("dry_run", "Dry run: report actions without input"),
                                            ("topmost", "Keep panel on top"),
                                            ("notify_session_summary", "Session start, stop and pause summaries"),
                                            ("notify_rare_catches", "Manually reported notable catches"),
                                            ("notify_alerts", "Safety stop alerts"),
                                            ("include_screenshot", "Attach raw game screenshot to alerts/catches")), start=len(fields)):
            variable = tk.BooleanVar(value=self.cfg[key])
            self.variables[key] = variable
            ttk.Checkbutton(settings, text=label, variable=variable).grid(row=row, column=0, columnspan=2, sticky="w")
        ttk.Button(settings, text="Save settings", command=self.save_settings).grid(row=len(fields) + 6, column=0, columnspan=2, sticky="w", pady=(5, 0))

        calibration = ttk.LabelFrame(body, text="Client-relative calibration", padding=8)
        calibration.pack(fill="x", pady=8)
        for key, label in (("cast_point", "Cast point"), ("water_roi", "Bite area"), ("reel_roi", "Reel track")):
            ttk.Button(calibration, text=label, command=lambda k=key: self.calibrate(k)).pack(side="left", padx=(0, 5))
        ttk.Button(calibration, text="Reset areas", command=self.reset_areas).pack(side="left")
        ttk.Button(body, text="Report notable catch", command=self.report_notable_catch).pack(anchor="w", pady=(0, 4))
        footer = tk.Frame(body)
        footer.pack(side="bottom", fill="x", pady=(8, 0))
        muted = "#687582"
        author_line = tk.Frame(footer)
        author_line.pack(fill="x")
        credit = tk.Label(author_line, text="Developed by Daniel John Basilan (@iSkaDoodle)", fg=muted,
                          font=("Segoe UI", 10))
        credit.pack(side="left")
        credit.bind("<Button-1>", lambda _: webbrowser.open("https://github.com/iSkaDoodle"))
        credit.configure(cursor="hand2")
        portfolio = tk.Label(author_line, text="Portfolio", fg=muted,
                             font=("Segoe UI", 10, "underline"), cursor="hand2")
        portfolio.pack(side="right")
        portfolio.bind("<Button-1>", lambda _: webbrowser.open("https://iskadoodle.github.io/developer-portfolio/"))
        github = tk.Label(footer, text="v1.0.0 • by @iSkaDoodle", fg=muted,
                          font=("Segoe UI", 10, "underline"), cursor="hand2")
        github.pack(anchor="e")
        github.bind("<Button-1>", lambda _: webbrowser.open("https://github.com/iSkaDoodle"))
        self.log = tk.Text(body, height=5, state="disabled", wrap="word")
        self.log.pack(fill="both", expand=True)

    def _log(self, message: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", message + "\n")
        if int(self.log.index("end-1c").split(".")[0]) > 100:
            self.log.delete("1.0", "2.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def save_settings(self) -> bool:
        if self.worker and self.worker.is_alive():
            self.status.set("Stop the current run before changing settings.")
            return False
        try:
            candidate = dict(self.cfg)
            for key, variable in self.variables.items():
                raw = variable.get()
                default = DEFAULT[key]
                candidate[key] = raw if isinstance(default, str) else (
                    bool(raw) if isinstance(default, bool) else type(default)(raw))
            self.cfg = validate(candidate)
            save(self.cfg)
            self.notifier.configure(self.cfg["webhook_url"])
            self.attributes("-topmost", self.cfg["topmost"])
            self.status.set("Settings saved. " + ("Dry run enabled." if self.cfg["dry_run"] else "Live input enabled."))
            return True
        except (ValueError, TypeError) as exc:
            self.status.set(str(exc))
            return False

    def calibrate(self, key: str) -> None:
        if self.worker and self.worker.is_alive():
            self.status.set("Stop before calibrating.")
            return
        def done(value: dict) -> None:
            try:
                candidate = validate({**self.cfg, key: value})
                save(candidate)
                self.cfg = candidate
                self.status.set(f"Saved {key}. Run Screen Check.")
            except ValueError as exc:
                self.status.set(str(exc))
        select(self, "point" if key == "cast_point" else "roi", done)

    def reset_areas(self) -> None:
        if self.worker and self.worker.is_alive():
            self.status.set("Stop before resetting calibration.")
            return
        for key in ("cast_point", "water_roi", "reel_roi"):
            self.cfg[key] = dict(DEFAULT[key])
        save(self.cfg)
        self.status.set("Default areas restored. Run Screen Check.")

    def report_notable_catch(self) -> None:
        if not self.cfg["notify_rare_catches"]:
            self.status.set("Enable notable catch notices in settings first.")
            return
        if self.runner is None or self.runner.catches < 1:
            self.status.set("No confirmed catch in this session yet.")
            return
        item = simpledialog.askstring("Notable catch", "Caught item name:", parent=self)
        if not item or not item.strip():
            return
        rarity = simpledialog.askstring("Notable catch", "Rarity name:", parent=self)
        if not rarity or not rarity.strip():
            return
        screenshot = self._raw_screenshot() if self.cfg["include_screenshot"] else None
        if self.notifier.enqueue("Notable Catch", self.runner._stats(), item=item,
                                 rarity=rarity, screenshot=screenshot):
            self.status.set("Notable catch notice queued.")

    def _raw_screenshot(self) -> bytes | None:
        client = roblox_client()
        if client is None:
            return None
        try:
            grabber = Grabber()
            try:
                frame = grabber.grab(client)
            finally:
                grabber.close()
            if frame is None:
                return None
            ok, encoded = cv2.imencode(".png", frame)
            return encoded.tobytes() if ok else None
        except (OSError, cv2.error):
            return None

    def _bind_hotkeys(self) -> None:
        try:
            for key, action in (("f7", "start"), ("f8", "stop"), ("f9", "check")):
                keyboard.add_hotkey(key, lambda a=action: self._hotkey(a))
        except Exception as exc:
            self.status.set(f"Global hotkeys unavailable: {exc}")

    def _hotkey(self, action: str) -> None:
        if action == "stop":
            self.stop_event.set()
            if self.runner is not None:
                self.runner.input.release()
        self.events.put(("hotkey", action))

    def start(self, delayed: bool = False) -> None:
        if self.worker and self.worker.is_alive():
            self.status.set("Already running.")
            return
        if self.pending_start is not None:
            self.after_cancel(self.pending_start)
            self.pending_start = None
        client = roblox_client()
        if client is None:
            self.status.set("Roblox window not found.")
            return
        if not focused(client):
            if delayed:
                self.status.set("Roblox was not focused. Press F7 or Start again after focusing it.")
                return
            self.status.set("Focus Roblox now. Start will be checked in 3 seconds.")
            self.pending_start = self.after(3000, self.start, True)
            return
        if not self.save_settings():
            return
        self.stop_event = threading.Event()
        self.runner = Runner(dict(self.cfg), self.stop_event,
                             lambda kind, value: self.events.put((kind, value)), self.notifier)
        self.worker = threading.Thread(target=self.runner.run, daemon=True)
        self.worker.start()
        self.state.set("starting")
        self.status.set("Dry run: no input." if self.cfg["dry_run"] else "Live input active. F8 stops.")

    def stop(self) -> None:
        if self.pending_start is not None:
            self.after_cancel(self.pending_start)
            self.pending_start = None
        self.stop_event.set()
        if self.runner is not None:
            self.runner.input.release()
        self.status.set("Stopped; held input released.")

    def screen_check(self) -> None:
        client = roblox_client()
        if client is None:
            self.status.set("Roblox window not found.")
            return
        grabber = Grabber()
        try:
            frame = grabber.grab(client)
        finally:
            grabber.close()
        if frame is None:
            self.status.set("Capture failed.")
            return
        observation = observe_fishing(frame, self.cfg)
        result = ("Blocking popup" if blocking_overlay(frame) else
                  f"Bite: {observation.bite} ({observation.bite_source}); "
                  f"reel track: {observation.track} ({observation.reel_source})")
        self.status.set(result)
        self._log(result)

    def _drain(self) -> None:
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "hotkey":
                    {"start": self.start, "stop": self.stop, "check": self.screen_check}[value]()
                elif kind == "state":
                    self.state.set(str(value))
                    self._log(f"State: {value}")
                elif kind == "paused":
                    self.status.set(str(value))
                    self._log(f"Paused: {value}")
                elif kind == "status":
                    self.status.set(str(value))
                elif kind == "action" and self.cfg["dry_run"]:
                    self._log(str(value))
                elif kind == "stats":
                    self.stats.set(f"Catches {value['catches']} | Attempts {value['attempts']} | Failures {value['failed_attempts']}")
                elif kind == "retry":
                    self._log(str(value))
                elif kind == "notification":
                    self.status.set(str(value))
                    self._log(str(value))
                elif kind == "done" and value == "Stopped":
                    self.state.set("idle")
        except queue.Empty:
            pass
        self.after(50, self._drain)

    def close(self) -> None:
        if self._closing:
            return
        self._closing = True
        self.stop()
        keyboard.unhook_all_hotkeys()
        deadline = time.monotonic() + 2.0
        def finish() -> None:
            if ((self.worker and self.worker.is_alive()) or self.notifier.pending) and time.monotonic() < deadline:
                self.after(50, finish)
            else:
                self.destroy()
        finish()


def main() -> None:
    if sys.platform != "win32":
        raise SystemExit("Link Start Fishing requires Windows.")
    App().mainloop()


if __name__ == "__main__":
    main()
