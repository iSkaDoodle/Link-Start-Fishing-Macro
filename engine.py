from __future__ import annotations

import threading
import time
from typing import Callable

import cv2

from discord_webhook import DiscordWebhook
from input_win import Input
from vision import ReelBar, blocking_overlay, crop, observe_fishing, observe_reel, reel_track
from window import Grabber, focused, roblox_client

Report = Callable[[str, object], None]


def reel_command(
    bar: ReelBar, previous_cursor: int | None, previous_target: int | None,
    held: bool, kp: float, kd: float, kf: float, margin: float,
    deadband: float, phase_s: float,
) -> tuple[bool, float, float, float]:
    """Pure bar damping, fish feedforward, and center duty-cycle decision."""
    if bar.target_x is None:
        raise ValueError("Reel command requires a resolved fish position")
    cursor_dx = 0 if previous_cursor is None else bar.cursor_x - previous_cursor
    target_dx = 0 if previous_target is None else bar.target_x - previous_target
    predicted_cursor = bar.cursor_x + cursor_dx * kd
    predicted_target = bar.target_x + target_dx * kf
    error = predicted_target - predicted_cursor
    if abs(error) <= deadband:
        # A fixed short cycle avoids reacting to each pixel of center jitter.
        duty = max(.2, min(.8, .5 + kp * error / max(1, deadband) * .3))
        desired_hold = phase_s % .12 < duty * .12
    elif kp * error > margin:
        desired_hold = True
    elif kp * error < -margin:
        desired_hold = False
    else:
        desired_hold = held
    return desired_hold, predicted_cursor, predicted_target, error


class Runner:
    def __init__(self, config: dict, stop: threading.Event, report: Report,
                 notifier: DiscordWebhook | None = None) -> None:
        self.cfg = config
        self.stop = stop
        self.report = report
        self.notifier = notifier
        self.started_at = time.monotonic()
        self.attempts = 0
        self.catches = 0
        self.failed_attempts = 0
        self.consecutive_failures = 0
        self._cast_due_at = 0.0
        self._last_reel_progress = 0.0
        self.input = Input(bool(config["dry_run"]), lambda msg: report("action", msg), stop.is_set)
        self.grabber: Grabber | None = None
        self.state = "starting"
        self.state_at = time.monotonic()
        self._last_status = ""
        self._last_status_at = 0.0
        self._bite_seen = 0
        self._bar_lost_at = 0.0
        self._previous_cursor: int | None = None
        self._previous_target: int | None = None
        self._previous_reel_at = 0.0
        self._missing_marker_frames = 0
        self._missing_marker_at = 0.0
        self._missing_bar_at = 0.0

    def set_state(self, state: str, detail: str = "") -> None:
        if self.state != state:
            self.state = state
            self.state_at = time.monotonic()
            self.report("state", state)
            self._last_status = ""
        if detail:
            self.status(detail)

    def status(self, text: str) -> None:
        now = time.monotonic()
        if now - self._last_status_at >= .1 and (text != self._last_status or now - self._last_status_at > 2):
            self.report("status", text)
            self._last_status = text
            self._last_status_at = now

    def _wait(self, seconds: float) -> bool:
        return self.stop.wait(max(0, seconds))

    def _pause(self, reason: str) -> None:
        self.input.release()
        self.set_state("paused", reason)
        self.report("paused", reason)
        if self.cfg["notify_session_summary"]:
            self._notice("Pause", message="Session paused. Please check the game window.")
        if self.cfg["notify_alerts"]:
            self._notice("Alert", message=self._user_alert(reason), screenshot=self._screenshot())

    @staticmethod
    def _user_alert(reason: str) -> str:
        """Do not send raw exception or detector details to Discord."""
        lower = reason.lower()
        if "focus" in lower:
            return "Roblox lost focus. Return to the game, then start again."
        if "window not found" in lower:
            return "Roblox was not found. Open the game, then start again."
        if "popup" in lower or "disconnect" in lower:
            return "A game popup or disconnect needs your attention. Clear it, then start again."
        if "capture" in lower:
            return "Screen capture stopped working. Check Roblox, then start again."
        if "consecutive failures" in lower:
            return "Fishing paused after repeated failed attempts. Check calibration, then start again."
        return "Fishing paused because the game screen could not be confirmed. Check the game, then start again."

    def _stats(self) -> dict:
        return {"catches": self.catches, "failed_attempts": self.failed_attempts,
                "attempts": self.attempts, "elapsed_s": time.monotonic() - self.started_at}

    def _report_stats(self) -> None:
        self.report("stats", self._stats())

    def _notice(self, kind: str, *, message: str = "", screenshot: bytes | None = None) -> None:
        if self.notifier is not None:
            self.notifier.enqueue(kind, self._stats(), message=message, screenshot=screenshot)

    def _screenshot(self) -> bytes | None:
        if not self.cfg["include_screenshot"] or self.grabber is None:
            return None
        client = roblox_client()
        frame = self.grabber.grab(client) if client is not None else None
        if frame is None:
            return None
        try:
            ok, encoded = cv2.imencode(".png", frame)
            return encoded.tobytes() if ok else None
        except cv2.error:
            return None

    def _schedule_cast(self, now: float, detail: str) -> None:
        self.set_state("fish_cast", detail)
        self._cast_due_at = now + float(self.cfg["retry_settle_s"])

    def _failed(self, reason: str, now: float) -> None:
        self.input.release()
        self.failed_attempts += 1
        self.consecutive_failures += 1
        self.report("retry", reason)
        self._report_stats()
        if self.consecutive_failures >= int(self.cfg["max_consecutive_failures"]):
            self._pause(f"{self.consecutive_failures} consecutive failures. Check calibration and restart explicitly.")
        else:
            self.report("retry", f"Retrying in {float(self.cfg['retry_settle_s']):.1f}s")
            self._schedule_cast(now, reason)

    def _caught(self, now: float) -> None:
        self.input.release()
        self.catches += 1
        self.consecutive_failures = 0
        self._schedule_cast(now, "Catch confirmed; recasting")
        self._report_stats()

    def run(self) -> None:
        try:
            self.grabber = Grabber()
            self._run()
        except Exception as exc:
            self._pause(f"Error: {exc}")
        finally:
            self.input.release()
            if self.stop.is_set() and self.cfg["notify_session_summary"]:
                self._notice("Stop")
            if self.grabber is not None:
                self.grabber.close()
            self.report("done", "Stopped" if self.stop.is_set() else self.state)

    def _run(self) -> None:
        client = roblox_client()
        if client is None:
            self._pause("Roblox window not found. Open the game, then restart.")
            return
        if not focused(client):
            self._pause("Focus Roblox, then restart with F7.")
            return
        self.set_state("fish_equip")
        if self.cfg["notify_session_summary"]:
            self._notice("Start")
        missing = 0
        next_tick = time.perf_counter()
        paced_state = self.state
        while not self.stop.is_set():
            client = roblox_client()
            if client is None or not focused(client):
                self._pause("Roblox lost focus. Focus it and restart explicitly.")
                return
            frame = (self.grabber.grab_roi(client, self.cfg["reel_roi"])
                     if self.state == "fish_reel" else self.grabber.grab(client))
            if frame is None:
                missing += 1
                if missing >= 10:
                    self._pause("Screen capture failed repeatedly. Restart after checking Roblox.")
                    return
                self._wait(0.05)
                continue
            missing = 0
            now = time.monotonic()
            self._fishing(frame, client, now)
            if self.state == "paused":
                return
            period = 1 / 60 if self.state == "fish_reel" else .016
            clock = time.perf_counter()
            if self.state != paced_state or next_tick < clock:
                next_tick = clock + period
            else:
                next_tick += period
            paced_state = self.state
            self._wait(max(0.0, next_tick - time.perf_counter()))

    def _cast(self, client) -> None:
        if self.stop.is_set():
            return
        point = self.cfg["cast_point"]
        x = client.x + round(float(point["x"]) * client.w)
        y = client.y + round(float(point["y"]) * client.h)
        self.input.point(x, y)
        self.input.click()
        if self.stop.is_set():
            return
        self.attempts += 1
        self._report_stats()
        self._cast_due_at = 0.0
        self.report("action", "Would cast" if self.input.dry_run else "Cast")
        self.set_state("fish_wait", "Waiting for a bite")
        self._bite_seen = 0

    def _fishing(self, frame, client, now: float) -> None:
        if self.state == "fish_reel":
            track, bar = observe_reel(frame)
            fishing = None
        else:
            fishing = observe_fishing(frame, self.cfg)
            selected_reel = crop(frame, self.cfg["reel_roi"])[0]
            track, bar = observe_reel(selected_reel)
            if blocking_overlay(frame):
                self._pause("Blocking popup or disconnect detected. Clear it, then restart explicitly.")
                return

        # The track signature starts the minigame on its first visible frame.
        entered_reel = track and self.state in ("fish_wait", "fish_bite")
        if entered_reel:
            self.set_state("fish_reel", "Reel track detected")
            self._bar_lost_at = 0.0
            self._previous_cursor = None
            self._previous_target = None
            self._previous_reel_at = now
            self._missing_marker_frames = 0
            self._missing_marker_at = 0.0
            self._missing_bar_at = 0.0
            self._last_reel_progress = 0.0
            if bar is not None and bar.target_x is not None and bar.cursor_x < bar.target_x and not self.stop.is_set():
                self.input.mouse_down()

        if self.state == "fish_equip":
            if not self.stop.is_set():
                self.input.key(self.cfg["rod_key"])
                self.set_state("fish_cast", "Rod key pressed")
            return
        if self.state == "fish_cast":
            if track:
                if now - self.state_at > 2.0:
                    self._pause("Reel track remained visible during recovery. Inspect the screen, then restart.")
                return
            due = self._cast_due_at or self.state_at + float(self.cfg["cast_settle_s"])
            if now >= due:
                self._cast(client)
            return
        if self.state == "fish_wait":
            self._bite_seen = self._bite_seen + 1 if fishing.bite else 0
            if self._bite_seen >= 2:
                if not self.stop.is_set():
                    self.input.click()
                    self.set_state("fish_bite", f"Bite seen by {fishing.bite_source}; waiting for reel bar")
            elif now - self.state_at >= float(self.cfg["bite_timeout_s"]):
                if not self.stop.is_set():
                    self.input.release()
                    self.input.click()
                    if not self.stop.is_set():
                        self._failed("No bite before timeout", now)
            else:
                remaining = max(0, round(float(self.cfg["bite_timeout_s"]) - (now - self.state_at)))
                self.status(f"Waiting for bite ({remaining}s before recast)")
            return
        if self.state == "fish_bite":
            if now - self.state_at > 4.0:
                if not self.stop.is_set():
                    self.input.release()
                    self.input.click()
                    if not self.stop.is_set():
                        self._failed("Reel track did not appear after bite", now)
            return
        if self.state != "fish_reel":
            return
        if now - self.state_at > float(self.cfg["reel_timeout_s"]):
            self._failed("Reel timed out", now)
            return
        if not track:
            self.input.release()
            self._previous_cursor = None
            self._previous_target = None
            self._missing_marker_frames = 0
            self._missing_marker_at = 0.0
            self._missing_bar_at = 0.0
            if not self._bar_lost_at:
                self._bar_lost_at = now
            if now - self._bar_lost_at >= float(self.cfg["reel_end_debounce_s"]):
                full = self.grabber.grab(client) if self.grabber is not None else None
                if full is None:
                    self._pause("Could not verify the screen after reeling.")
                    return
                if blocking_overlay(full):
                    self._pause("Blocking popup detected after reeling. Clear it, then restart explicitly.")
                    return
                if reel_track(crop(full, self.cfg["reel_roi"])[0]):
                    self._bar_lost_at = 0.0
                    return
                if self._last_reel_progress >= .97:
                    self._caught(now)
                else:
                    self._failed("Reel ended before progress completed", now)
            return
        self._bar_lost_at = 0.0
        if bar is None:
            self.input.release()
            self._previous_cursor = None
            self._previous_target = None
            self._missing_marker_frames = 0
            self._missing_marker_at = 0.0
            if not self._missing_bar_at:
                self._missing_bar_at = now
            if now - self._missing_bar_at >= .25:
                self._pause("Reel track visible but catch bar is unrecognized.")
            return
        self._missing_bar_at = 0.0
        self._last_reel_progress = bar.progress
        marker_missing = bar.target_x is None
        if marker_missing:
            self._missing_marker_frames += 1
            if not self._missing_marker_at:
                self._missing_marker_at = now
            if self._missing_marker_frames > 10 and now - self._missing_marker_at >= .25:
                self._pause("Fish marker remained hidden for over 10 frames. Inspect the reel screen, then restart.")
                return
            # The bar is still recognized. Hover at its center until the marker returns.
            bar = ReelBar(bar.cursor_x, bar.cursor_x, bar.width)
        else:
            self._missing_marker_frames = 0
            self._missing_marker_at = 0.0
        previous = self._previous_cursor if now - self._previous_reel_at < .25 else None
        previous_target = self._previous_target if previous is not None else None
        desired_hold, _, _, _ = reel_command(
            bar, previous, previous_target, self.input.held,
            float(self.cfg["fish_kp"]), float(self.cfg["fish_kd"]),
            float(self.cfg["fish_kf"]), float(self.cfg["fish_tolerance_px"]),
            float(self.cfg["fish_deadband_px"]), now - self.state_at)
        if entered_reel and bar.cursor_x < bar.target_x:
            desired_hold = True
        self._previous_cursor = bar.cursor_x
        self._previous_target = None if marker_missing else bar.target_x
        self._previous_reel_at = now
        if self.stop.is_set():
            return
        if desired_hold:
            self.input.mouse_down()
        else:
            self.input.mouse_up()
        self.status("Reeling: hold" if desired_hold else "Reeling: release")
