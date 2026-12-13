"""Fishing-only Tkinter control panel and global hotkeys.

Copyright (c) 2026 iSkaDoodle - https://github.com/iSkaDoodle
"""
from __future__ import annotations

import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk

import cv2
import keyboard

from calibration import select
from config import DEFAULT, load, save, validate
from discord_webhook import DiscordWebhook
from engine import Runner
from vision import blocking_overlay, observe_fishing
from window import Grabber, focused, roblox_client


TIMERS = (
    ("cast_settle_s", "Initial cast delay (s)"),
    ("bite_timeout_s", "Bite timeout (s)"),
    ("reel_timeout_s", "Reel timeout (s)"),
    ("retry_settle_s", "Retry delay (s)"),
    ("max_consecutive_failures", "Max consecutive failures"),
)
TRACKING = (
    ("fish_tolerance_px", "Steering margin (px)"),
    ("fish_deadband_px", "Center deadband (px)"),
    ("fish_kp", "Proportional gain"),
    ("fish_kd", "Catch bar damping"),
    ("fish_kf", "Fish lead"),
    ("reel_end_debounce_s", "Reel end debounce (s)"),
)
CALIBRATION = (
    ("cast_point", "Cast Point"),
    ("water_roi", "Bite Area"),
    ("reel_roi", "Reel Track"),
)


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Link Start Fishing v1.1.0 - by iSkaDoodle")
        self.geometry("315x440")
        self.minsize(295, 380)
        self.cfg = load()
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.notifier = DiscordWebhook(self.cfg["webhook_url"],
                                       lambda message: self.events.put(("notification", message)))
        self.stop_event = threading.Event()
        self.worker: threading.Thread | None = None
        self.runner: Runner | None = None
        self.pending_start: str | None = None
        self._closing = False
        self._calibrating = False
        self._mini = False
        self._expanded_geometry = "315x440"
        self._saved_after: str | None = None
        self.state = tk.StringVar(value="idle")
        self.status = tk.StringVar(value="Step 1: Calibrate screen areas, then press Start (F7).")
        self.hero_title = tk.StringVar(value="IDLE")
        self.badge_text = tk.StringVar(value="IDLE")
        self.compact_stats = tk.StringVar(value="Catches: 0 | Attempts: 0 | Fails: 0")
        self.mini_stats = tk.StringVar(value="C: 0 / A: 0")
        self.activity_text = tk.StringVar(value="Calibrate, then press F9 to check.")
        self.status.trace_add("write", lambda *_: self._activity(self.status.get()))
        self.dry_run_text = tk.StringVar()
        self.save_feedback = tk.StringVar()
        self.stat_values = {name: tk.StringVar(value="0") for name in ("Catches", "Attempts", "Failures")}
        self.variables: dict[str, tk.Variable] = {}
        self.calibration_labels: dict[str, ttk.Label] = {}
        self.notable_name = tk.StringVar()
        self.notable_rarity = tk.StringVar()
        self._style()
        self._build()
        self._refresh_calibration()
        self._refresh_dry_run()
        self._refresh_hero()
        self.attributes("-topmost", self.cfg["topmost"])
        self._bind_hotkeys()
        self.after(50, self._drain)
        self.protocol("WM_DELETE_WINDOW", self.close)

    def _style(self) -> None:
        self.configure(background="#f3f6fa")
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TFrame", background="#f3f6fa")
        style.configure("TLabel", background="#f3f6fa", foreground="#1d2b3a", font=("Segoe UI", 9))
        style.configure("Muted.TLabel", foreground="#617184")
        style.configure("Title.TLabel", font=("Segoe UI", 13, "bold"))
        style.configure("TButton", font=("Segoe UI", 9), padding=(5, 3))
        style.configure("Primary.TButton", font=("Segoe UI", 9, "bold"), padding=(5, 3),
                        background="#2765ce", foreground="#ffffff")
        style.map("Primary.TButton", background=[("active", "#1f55b1"), ("disabled", "#9aadc7")])
        style.configure("Stop.TButton", font=("Segoe UI", 9, "bold"), padding=(5, 3),
                        background="#e8edf4", foreground="#1d2b3a")
        style.map("Stop.TButton", background=[("active", "#d9e1eb")])
        style.configure("TEntry", padding=(5, 3), font=("Segoe UI", 9))
        style.configure("TCombobox", padding=(5, 3), font=("Segoe UI", 9))
        style.configure("TCheckbutton", background="#ffffff", font=("Segoe UI", 9))
        style.configure("Card.TLabelframe", background="#ffffff", borderwidth=1, relief="solid")
        style.configure("Card.TLabelframe.Label", background="#f3f6fa", foreground="#34475c",
                        font=("Segoe UI", 9, "bold"))
        style.configure("Card.TFrame", background="#ffffff")
        style.configure("Card.TLabel", background="#ffffff")
        style.configure("Instruction.TLabel", background="#ffffff", foreground="#52657a",
                        font=("Segoe UI", 8))
        style.configure("InlineStats.TLabel", background="#ffffff", foreground="#34475c",
                        font=("Segoe UI", 8))
        style.configure("Activity.TLabel", foreground="#52657a", font=("Segoe UI", 8))
        style.configure("Footer.TLabel", foreground="#617184", font=("Segoe UI", 8))
        style.configure("Idle.Badge.TLabel", background="#e8eef5", foreground="#38536e", padding=(5, 2))
        style.configure("Running.Badge.TLabel", background="#d9f4e5", foreground="#11643b", padding=(5, 2))
        style.configure("Calibrating.Badge.TLabel", background="#fff0ce", foreground="#85550f", padding=(5, 2))
        style.configure("Error.Badge.TLabel", background="#fbe1df", foreground="#a12e2d", padding=(5, 2))
        style.configure("Dry.Badge.TLabel", background="#fff0ce", foreground="#85550f", padding=(4, 1), font=("Segoe UI", 8))
        style.configure("Live.Badge.TLabel", background="#e7edf4", foreground="#3c5873", padding=(4, 1), font=("Segoe UI", 8))
        style.configure("Set.TLabel", background="#ffffff", foreground="#148047")
        style.configure("Unset.TLabel", background="#ffffff", foreground="#8a5960")
        style.configure("TNotebook", background="#f3f6fa", borderwidth=0)
        style.configure("TNotebook.Tab", font=("Segoe UI", 8), padding=(5, 3))

    def _card(self, parent: ttk.Frame, title: str) -> ttk.LabelFrame:
        card = ttk.LabelFrame(parent, text=title, style="Card.TLabelframe", padding=(8, 6))
        card.pack(fill="x", pady=3)
        return card

    def _page(self, title: str, *, scroll: bool = True) -> ttk.Frame:
        host = ttk.Frame(self.tabs)
        if not scroll:
            content = ttk.Frame(host, padding=(4, 2))
            content.pack(fill="both", expand=True)
            self.tabs.add(host, text=title)
            return content
        canvas = tk.Canvas(host, background="#f3f6fa", highlightthickness=0)
        scrollbar = ttk.Scrollbar(host, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        content = ttk.Frame(canvas, padding=(4, 2))
        window_id = canvas.create_window((0, 0), window=content, anchor="nw")
        content.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(window_id, width=event.width))
        self.tabs.add(host, text=title)
        return content

    def _build(self) -> None:
        shell = ttk.Frame(self, padding=(5, 4))
        self.expanded_shell = shell
        shell.pack(fill="both", expand=True)
        shell.columnconfigure(0, weight=1)
        shell.rowconfigure(1, weight=1)
        heading = ttk.Frame(shell)
        heading.grid(row=0, column=0, sticky="ew", pady=(0, 3))
        ttk.Label(heading, text="Link Start Fishing", style="Title.TLabel").pack(side="left")
        ttk.Button(heading, text="Mini", command=self.toggle_mini).pack(side="right")
        self.tabs = ttk.Notebook(shell)
        self.tabs.grid(row=1, column=0, sticky="nsew")
        dashboard = self._page("Dashboard", scroll=False)
        discord = self._page("Discord Alerts")
        advanced = self._page("Advanced Tuning")
        self._dashboard(dashboard)
        self._discord(discord)
        self._advanced(advanced)

        actions = ttk.Frame(shell)
        actions.grid(row=2, column=0, sticky="ew", pady=3)
        ttk.Label(actions, textvariable=self.save_feedback, style="Muted.TLabel").pack(side="left")
        self.save_button = ttk.Button(actions, text="Save Settings", command=self.save_settings)
        self.save_button.pack(side="right")

        self.footer = ttk.Frame(shell)
        self.footer.grid(row=3, column=0, sticky="ew")
        ttk.Label(self.footer, text="Credits to: iSkaDoodle", style="Footer.TLabel").pack(side="left")
        ttk.Label(self.footer, text="v1.1.0", style="Footer.TLabel").pack(side="right")
        self._build_mini()
        self.bind_all("<MouseWheel>", self._scroll_current_tab, add="+")

    def _build_mini(self) -> None:
        mini = ttk.Frame(self, padding=(5, 4))
        self.mini_shell = mini
        first = ttk.Frame(mini)
        first.pack(fill="x", pady=(10, 4))
        self.mini_badge = ttk.Label(first, textvariable=self.hero_title, style="Idle.Badge.TLabel")
        self.mini_badge.pack(side="left")
        ttk.Label(first, textvariable=self.mini_stats, style="Muted.TLabel").pack(side="right")
        controls = ttk.Frame(mini)
        controls.pack(fill="x")
        for column, (label, command, style) in enumerate((
                ("Start (F7)", self.start, "Primary.TButton"),
                ("Stop (F8)", self.stop, "Stop.TButton"),
                ("Expand", self.toggle_mini, "TButton"))):
            ttk.Button(controls, text=label, command=command, style=style).grid(
                row=0, column=column, sticky="ew", padx=(0 if column == 0 else 2, 0))
            controls.columnconfigure(column, weight=1)

    def toggle_mini(self) -> None:
        if self._mini:
            self.mini_shell.pack_forget()
            self.expanded_shell.pack(fill="both", expand=True)
            self.minsize(295, 380)
            self.geometry(self._expanded_geometry)
            self._mini = False
        else:
            self._expanded_geometry = self.geometry()
            x, y = self.winfo_x(), self.winfo_y()
            self.expanded_shell.pack_forget()
            self.mini_shell.pack(fill="both", expand=True)
            self.minsize(250, 95)
            self.geometry(f"260x105+{x}+{y}")
            self._mini = True

    def _scroll_current_tab(self, event) -> None:
        tab = self.tabs.nametowidget(self.tabs.select())
        canvas = next((child for child in tab.winfo_children() if isinstance(child, tk.Canvas)), None)
        if canvas is not None:
            canvas.yview_scroll(-int(event.delta / 120), "units")

    def _dashboard(self, parent: ttk.Frame) -> None:
        strip = ttk.Frame(parent, style="Card.TFrame", padding=(8, 6))
        strip.pack(fill="x", pady=3)
        self.state_badge = ttk.Label(strip, textvariable=self.hero_title, style="Idle.Badge.TLabel")
        self.state_badge.pack(side="left")
        ttk.Label(strip, textvariable=self.compact_stats, style="InlineStats.TLabel").pack(side="right")

        controls = ttk.Frame(parent)
        controls.pack(fill="x", pady=3)
        for column, (label, command, style) in enumerate((
                ("Start (F7)", self.start, "Primary.TButton"),
                ("Stop (F8)", self.stop, "Stop.TButton"),
                ("Check (F9)", self.screen_check, "TButton"))):
            ttk.Button(controls, text=label, command=command, style=style).grid(
                row=0, column=column, sticky="ew", padx=(0 if column == 0 else 2, 0))
            controls.columnconfigure(column, weight=1)

        quick = self._card(parent, "Quick Setup")
        row = ttk.Frame(quick, style="Card.TFrame")
        row.pack(fill="x", pady=2)
        ttk.Label(row, text="Rod Slot", style="Card.TLabel").pack(side="left")
        rod = tk.StringVar(value=str(self.cfg["rod_key"]))
        self.variables["rod_key"] = rod
        ttk.Combobox(row, textvariable=rod, values=tuple(str(i) for i in range(1, 10)) + ("0",),
                     state="readonly", width=2).pack(side="left", padx=(4, 0))
        topmost = tk.BooleanVar(value=self.cfg["topmost"])
        self.variables["topmost"] = topmost
        ttk.Checkbutton(row, text="Always on Top", variable=topmost).pack(side="right")
        dry = tk.BooleanVar(value=self.cfg["dry_run"])
        self.variables["dry_run"] = dry
        dry_row = ttk.Frame(quick, style="Card.TFrame")
        dry_row.pack(fill="x", pady=2)
        ttk.Checkbutton(dry_row, text="Dry Run (no input)", variable=dry,
                        command=self._dry_run_changed).pack(side="left")
        self.dry_badge = ttk.Label(quick, textvariable=self.dry_run_text, style="Live.Badge.TLabel")
        self.dry_badge.pack(anchor="w", pady=(2, 0))

        calibration = self._card(parent, "Calibration")
        grid = ttk.Frame(calibration, style="Card.TFrame")
        grid.pack(fill="x")
        for column, (key, label) in enumerate(CALIBRATION):
            cell = ttk.Frame(grid, style="Card.TFrame")
            cell.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 2, 0))
            line = ttk.Frame(cell, style="Card.TFrame")
            line.pack(fill="x")
            ttk.Label(line, text=label, style="Card.TLabel", font=("Segoe UI", 8)).pack(side="left")
            status = ttk.Label(line, style="Unset.TLabel", font=("Segoe UI", 8))
            status.pack(side="right")
            self.calibration_labels[key] = status
            ttk.Button(cell, text="Set", command=lambda k=key: self.calibrate(k)).pack(fill="x")
            grid.columnconfigure(column, weight=1)
        ttk.Button(calibration, text="Reset", command=self.reset_areas).pack(anchor="e", pady=(2, 0))

        ttk.Label(parent, textvariable=self.activity_text, style="Activity.TLabel").pack(
            anchor="w", padx=4, pady=3)

    def _discord(self, parent: ttk.Frame) -> None:
        connection = self._card(parent, "Webhook connection")
        ttk.Label(connection, text="Discord Webhook URL", style="Card.TLabel").pack(anchor="w")
        row = ttk.Frame(connection, style="Card.TFrame")
        row.pack(fill="x", pady=(6, 0))
        url = tk.StringVar(value=self.cfg["webhook_url"])
        self.variables["webhook_url"] = url
        ttk.Entry(row, textvariable=url, show="*").pack(side="left", fill="x", expand=True, padx=(0, 8))
        ttk.Button(row, text="Test Webhook", command=self.test_webhook).pack(side="right")
        ttk.Label(connection, text="Saved only in your ignored local config.json file.",
                  style="Instruction.TLabel").pack(anchor="w", pady=(7, 0))

        notices = self._card(parent, "What to send")
        choices = (
            ("notify_session_summary", "Session start/stop summaries"),
            ("notify_rare_catches", "Notable catch alerts"),
            ("notify_alerts", "Safety stop alerts"),
            ("include_screenshot", "Attach screenshot"),
        )
        for key, label in choices:
            variable = tk.BooleanVar(value=self.cfg[key])
            self.variables[key] = variable
            ttk.Checkbutton(notices, text=label, variable=variable).pack(anchor="w", pady=3)

        notable = self._card(parent, "Report notable catch")
        ttk.Label(notable, text="Fish or item name", style="Card.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Entry(notable, textvariable=self.notable_name).grid(row=1, column=0, sticky="ew", pady=(4, 10))
        ttk.Label(notable, text="Rarity (optional)", style="Card.TLabel").grid(row=2, column=0, sticky="w")
        ttk.Entry(notable, textvariable=self.notable_rarity).grid(row=3, column=0, sticky="ew", pady=(4, 10))
        ttk.Button(notable, text="Report Notable Catch", command=self.report_notable_catch).grid(
            row=4, column=0, sticky="w")
        notable.columnconfigure(0, weight=1)
        ttk.Label(notable, text="Available after a confirmed catch. Opening this tab during a live run may pause it.",
                  style="Instruction.TLabel", wraplength=570).grid(row=5, column=0, sticky="w", pady=(8, 0))

    def _advanced(self, parent: ttk.Frame) -> None:
        for title, fields in (("Timers & Retries", TIMERS), ("Reel Tracking & PID", TRACKING)):
            card = self._card(parent, title)
            for row, (key, label) in enumerate(fields):
                ttk.Label(card, text=label, style="Card.TLabel").grid(row=row, column=0, sticky="w", pady=4)
                variable = tk.StringVar(value=str(self.cfg[key]))
                self.variables[key] = variable
                ttk.Entry(card, textvariable=variable, width=16).grid(row=row, column=1, sticky="e", padx=(12, 0), pady=4)
            card.columnconfigure(0, weight=1)
        ttk.Button(parent, text="Restore Defaults", command=self.restore_defaults).pack(anchor="e")

    def _refresh_hero(self) -> None:
        state = self.state.get()
        if self._calibrating:
            title, badge, style = "IDLE", "CALIBRATING", "Calibrating.Badge.TLabel"
        elif state == "paused":
            title, badge, style = "STOPPED", "ERROR", "Error.Badge.TLabel"
        elif state in ("idle", "stopped"):
            title, badge, style = ("IDLE" if state == "idle" else "STOPPED"), "IDLE", "Idle.Badge.TLabel"
        else:
            title, badge, style = "FISHING", "RUNNING", "Running.Badge.TLabel"
        self.hero_title.set(title)
        self.badge_text.set(badge)
        self.state_badge.configure(style=style)
        self.mini_badge.configure(style=style)

    def _refresh_dry_run(self) -> None:
        enabled = bool(self.variables["dry_run"].get())
        self.dry_run_text.set("DRY RUN ACTIVE" if enabled else "LIVE INPUT ENABLED")
        self.dry_badge.configure(style="Dry.Badge.TLabel" if enabled else "Live.Badge.TLabel")

    def _dry_run_changed(self) -> None:
        if self.worker and self.worker.is_alive():
            self.variables["dry_run"].set(self.cfg["dry_run"])
            self.status.set("Stop the current run before changing Test Mode.")
        self._refresh_dry_run()

    def _refresh_calibration(self) -> None:
        for key, label in self.calibration_labels.items():
            is_set = self.cfg["calibrated"][key] or self.cfg[key] != DEFAULT[key]
            label.configure(text="✓" if is_set else "•",
                            style="Set.TLabel" if is_set else "Unset.TLabel")

    def _activity(self, message: str) -> None:
        clean = " ".join(str(message).split())
        self.activity_text.set(clean if len(clean) <= 43 else clean[:40] + "…")

    def _log(self, message: str) -> None:
        self._activity(message)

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
            self._refresh_dry_run()
            self.save_feedback.set("Saved ✓")
            if self._saved_after is not None:
                self.after_cancel(self._saved_after)
            self._saved_after = self.after(2500, lambda: self.save_feedback.set(""))
            self.status.set("Settings saved. Calibrate and run Screen Check before starting.")
            return True
        except (ValueError, TypeError) as exc:
            self.save_feedback.set("")
            self.status.set(str(exc))
            return False

    def restore_defaults(self) -> None:
        if self.worker and self.worker.is_alive():
            self.status.set("Stop before restoring tuning defaults.")
            return
        for key, _ in TIMERS + TRACKING:
            self.variables[key].set(str(DEFAULT[key]))
        if self.save_settings():
            self.status.set("Advanced tuning restored to defaults.")

    def calibrate(self, key: str) -> None:
        if self.worker and self.worker.is_alive():
            self.status.set("Stop before calibrating.")
            return
        self._calibrating = True
        self._refresh_hero()
        self.status.set(f"Select the {dict(CALIBRATION)[key].lower()} in the Roblox screenshot.")

        def done(value: dict) -> None:
            try:
                markers = dict(self.cfg["calibrated"])
                markers[key] = True
                candidate = validate({**self.cfg, key: value, "calibrated": markers})
                save(candidate)
                self.cfg = candidate
                self._refresh_calibration()
                self.status.set(f"{dict(CALIBRATION)[key]} set. Run Screen Check (F9).")
            except ValueError as exc:
                self.status.set(str(exc))

        win = select(self, "point" if key == "cast_point" else "roi", done)
        if win is None:
            self._calibrating = False
            self._refresh_hero()
            return

        def finished(event) -> None:
            if event.widget is win:
                self._calibrating = False
                self._refresh_hero()
        win.bind("<Destroy>", finished, add="+")

    def reset_areas(self) -> None:
        if self.worker and self.worker.is_alive():
            self.status.set("Stop before resetting calibration.")
            return
        for key, _ in CALIBRATION:
            self.cfg[key] = dict(DEFAULT[key])
        self.cfg["calibrated"] = dict(DEFAULT["calibrated"])
        save(self.cfg)
        self._refresh_calibration()
        self.status.set("Calibration reset. Set the three areas before starting.")

    def test_webhook(self) -> None:
        if self.worker and self.worker.is_alive():
            self.status.set("Stop the current run before testing the webhook.")
            return
        if not self.save_settings():
            return
        if not self.cfg["webhook_url"]:
            self.status.set("Enter a Discord Webhook URL first.")
            return
        stats = self.runner._stats() if self.runner is not None else {"attempts": 0, "catches": 0, "elapsed_s": 0}
        if self.notifier.enqueue("Test", stats):
            self.status.set("Test webhook queued.")

    def report_notable_catch(self) -> None:
        if not self.cfg["notify_rare_catches"]:
            self.status.set("Enable notable catch alerts and save settings first.")
            return
        if self.runner is None or self.runner.catches < 1:
            self.status.set("No confirmed catch in this session yet.")
            return
        item = self.notable_name.get().strip()
        rarity = self.notable_rarity.get().strip()
        if not item:
            self.status.set("Enter the fish or item name first.")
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
            self.status.set("Roblox window not found. Open Roblox and try again.")
            return
        if not focused(client):
            if delayed:
                self.status.set("Roblox was not focused. Focus it, then press F7 again.")
                return
            self.status.set("Focus Roblox now. Starting in 3 seconds.")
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
        self._refresh_hero()
        self.status.set("Dry run: actions are logged only." if self.cfg["dry_run"] else
                        "Fishing is running. Press F8 to stop and release input.")

    def stop(self) -> None:
        if self.pending_start is not None:
            self.after_cancel(self.pending_start)
            self.pending_start = None
        self.stop_event.set()
        if self.runner is not None:
            self.runner.input.release()
        self.state.set("stopped")
        self._refresh_hero()
        self.status.set("Stopped. Held input released.")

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
        result = ("Blocking popup detected. Clear it before starting." if blocking_overlay(frame) else
                  f"Bite: {'seen' if observation.bite else 'not seen'} ({observation.bite_source}); "
                  f"reel track: {'seen' if observation.track else 'not seen'} ({observation.reel_source}).")
        self.status.set(result)
        self._log(result)

    def _drain(self) -> None:
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "hotkey":
                    {"start": self.start, "stop": self.stop, "check": self.screen_check}[value]()
                elif kind == "state" and not self.stop_event.is_set():
                    self.state.set(str(value))
                    self._refresh_hero()
                    self._log("State: " + str(value))
                elif kind == "paused" and not self.stop_event.is_set():
                    self.state.set("paused")
                    self._refresh_hero()
                    self.status.set(str(value))
                    self._log("Paused: " + str(value))
                elif kind == "status" and not self.stop_event.is_set():
                    self.status.set(str(value))
                elif kind == "action" and self.cfg["dry_run"]:
                    self._log(str(value))
                elif kind == "stats":
                    self.stat_values["Catches"].set(str(value["catches"]))
                    self.stat_values["Attempts"].set(str(value["attempts"]))
                    self.stat_values["Failures"].set(str(value["failed_attempts"]))
                    self.compact_stats.set(
                        f"Catches: {value['catches']} | Attempts: {value['attempts']} | Fails: {value['failed_attempts']}")
                    self.mini_stats.set(f"C: {value['catches']} / A: {value['attempts']}")
                elif kind == "retry":
                    self._log(str(value))
                elif kind == "notification":
                    self.status.set(str(value))
                    self._log(str(value))
                elif kind == "done" and value == "Stopped":
                    self.state.set("stopped")
                    self._refresh_hero()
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
