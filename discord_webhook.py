"""Asynchronous, user-facing Discord notifications for fishing sessions."""
from __future__ import annotations

import json
import queue
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from typing import Callable


def valid_webhook_url(url: str) -> bool:
    if not url:
        return True
    try:
        parts = urllib.parse.urlsplit(url)
        if parts.port is not None:
            return False
    except ValueError:
        return False
    path = parts.path.split("/")
    return (parts.scheme == "https"
            and parts.hostname in {"discord.com", "discordapp.com", "canary.discord.com", "ptb.discord.com"}
            and parts.username is None and parts.password is None
            and len(path) == 5 and path[1:3] == ["api", "webhooks"]
            and bool(path[3]) and bool(path[4])
            and not parts.query and not parts.fragment)


def duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"


def plain(value: str, limit: int = 180) -> str:
    """Keep user-supplied text short and on one line."""
    return " ".join(str(value).split())[:limit] or "Unknown"


@dataclass(frozen=True)
class Notice:
    url: str
    kind: str
    stats: dict
    message: str = ""
    item: str = ""
    rarity: str = ""
    screenshot: bytes | None = None


class DiscordWebhook:
    def __init__(self, url: str, report: Callable[[str], None]) -> None:
        self._url = url.strip()
        self._report = report
        self._lock = threading.Lock()
        self._queue: queue.Queue[Notice] = queue.Queue(maxsize=24)
        self._disabled = False
        self._blank_reported = False
        self._thread = threading.Thread(target=self._work, name="FishingDiscord", daemon=True)
        self._thread.start()

    def configure(self, url: str) -> None:
        with self._lock:
            url = url.strip()
            if url != self._url:
                self._url = url
                self._disabled = False
                self._blank_reported = False

    @property
    def pending(self) -> int:
        return self._queue.unfinished_tasks

    def enqueue(self, kind: str, stats: dict, *, message: str = "", item: str = "",
                rarity: str = "", screenshot: bytes | None = None) -> bool:
        if kind not in {"Start", "Stop", "Pause", "Alert", "Notable Catch", "Test"}:
            raise ValueError("Unsupported notification kind")
        with self._lock:
            if not self._url:
                if not self._blank_reported:
                    self._blank_reported = True
                    self._report("Discord notifications skipped: no webhook URL configured.")
                return False
            if self._disabled:
                return False
            url = self._url
        try:
            self._queue.put_nowait(Notice(url, kind, dict(stats), message, item, rarity, screenshot))
            return True
        except queue.Full:
            self._report("Discord notification queue is full; notice skipped.")
            return False

    @staticmethod
    def _request(notice: Notice) -> urllib.request.Request:
        stats = notice.stats
        casts = max(0, int(stats.get("attempts", 0)))
        catches = max(0, int(stats.get("catches", 0)))
        elapsed = duration(float(stats.get("elapsed_s", 0)))
        fields = []
        if notice.kind in {"Start", "Stop", "Pause"}:
            fields = [
                {"name": "Session duration", "value": elapsed, "inline": True},
                {"name": "Total casts", "value": str(casts), "inline": True},
                {"name": "Total catches", "value": str(catches), "inline": True},
                {"name": "Success rate", "value": f"{100 * catches / casts if casts else 0:.1f}%", "inline": True},
            ]
            embed = {"title": f"Fishing Session · {notice.kind}",
                     "description": plain(notice.message) if notice.message else
                     {"Start": "Session started.", "Stop": "Session stopped.", "Pause": "Session paused."}[notice.kind],
                     "color": {"Start": 0x2E8B57, "Stop": 0x526477, "Pause": 0xE0A330}[notice.kind],
                     "fields": fields}
        elif notice.kind == "Notable Catch":
            embed = {"title": "Notable Catch", "color": 0xD9A441,
                     "fields": [
                         {"name": "Caught item", "value": plain(notice.item), "inline": True},
                         {"name": "Rarity", "value": plain(notice.rarity), "inline": True},
                         {"name": "Catch count", "value": str(catches), "inline": True},
                         {"name": "Session duration", "value": elapsed, "inline": True},
                     ]}
        elif notice.kind == "Alert":
            embed = {"title": "Fishing Needs Your Attention", "color": 0xD4483B,
                     "description": plain(notice.message)}
        else:
            embed = {"title": "Fishing Alerts Connected", "color": 0x2E8B57,
                     "description": "Test notification delivered successfully."}
        payload = {"allowed_mentions": {"parse": []}, "embeds": [embed]}
        if notice.screenshot is None:
            body = json.dumps(payload).encode("utf-8")
            content_type = "application/json"
        else:
            boundary = "Fishing" + uuid.uuid4().hex
            embed["image"] = {"url": "attachment://fishing.png"}
            body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"payload_json\"\r\n"
                    f"Content-Type: application/json\r\n\r\n{json.dumps(payload)}\r\n"
                    f"--{boundary}\r\nContent-Disposition: form-data; name=\"files[0]\"; filename=\"fishing.png\"\r\n"
                    f"Content-Type: image/png\r\n\r\n").encode("utf-8")
            body += notice.screenshot + f"\r\n--{boundary}--\r\n".encode("ascii")
            content_type = f"multipart/form-data; boundary={boundary}"
        return urllib.request.Request(notice.url, data=body,
                                      headers={"Content-Type": content_type, "User-Agent": "LinkStartFishing/1.0"},
                                      method="POST")

    def _work(self) -> None:
        while True:
            notice = self._queue.get()
            try:
                self._send(notice)
            except Exception:
                self._report("Discord notification skipped due to a send error.")
            finally:
                self._queue.task_done()

    def _send(self, notice: Notice) -> None:
        for _ in range(3):
            with self._lock:
                if notice.url != self._url or self._disabled:
                    return
            try:
                with urllib.request.urlopen(self._request(notice), timeout=5) as response:
                    response.read()
                return
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 404):
                    with self._lock:
                        if notice.url == self._url:
                            self._disabled = True
                    self._report("Discord notifications disabled: check the webhook URL.")
                    return
                if exc.code == 429:
                    try:
                        retry = float(exc.headers.get("Retry-After", "1"))
                    except (TypeError, ValueError):
                        retry = 1.0
                    time.sleep(min(10.0, max(.1, retry)))
                    continue
                self._report("Discord notification skipped: service rejected the request.")
                return
            except (urllib.error.URLError, TimeoutError, OSError):
                self._report("Discord notification skipped: service unreachable.")
                return
        self._report("Discord notification skipped: rate limit persisted.")
