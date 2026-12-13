from __future__ import annotations

import ctypes
import time
import threading
from ctypes import wintypes

import keyboard

user32 = ctypes.windll.user32
user32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
LEFT_DOWN = 0x0002
LEFT_UP = 0x0004


class MOUSEINPUT(ctypes.Structure):
    _fields_ = (
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    )


class INPUTUNION(ctypes.Union):
    _fields_ = (("mi", MOUSEINPUT),)


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = (("type", wintypes.DWORD), ("u", INPUTUNION))


def _mouse_event(flags: int) -> None:
    event = INPUT()
    event.type = 0
    event.mi = MOUSEINPUT(0, 0, 0, flags, 0, None)
    if user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(INPUT)) != 1:
        raise OSError("Windows rejected the mouse input")


class Input:
    def __init__(self, dry_run: bool, report, aborted=lambda: False) -> None:
        self.dry_run = dry_run
        self.report = report
        self.aborted = aborted
        self.held = False
        self._mouse_lock = threading.RLock()

    def point(self, x: int, y: int) -> None:
        if self.aborted():
            return
        if self.dry_run:
            self.report(f"Would aim at {x}, {y}")
        else:
            user32.SetCursorPos(int(x), int(y))

    def mouse_down(self) -> None:
        with self._mouse_lock:
            if self.held or self.aborted():
                return
            if not self.dry_run:
                _mouse_event(LEFT_DOWN)
            self.held = True

    def mouse_up(self) -> None:
        with self._mouse_lock:
            if not self.held:
                return
            if not self.dry_run:
                _mouse_event(LEFT_UP)
            self.held = False

    def click(self, hold_s: float = 0.035) -> None:
        if self.aborted():
            return
        self.mouse_down()
        end = time.monotonic() + max(0.01, hold_s)
        while not self.aborted() and time.monotonic() < end:
            time.sleep(max(0, min(.005, end - time.monotonic())))
        self.mouse_up()
        if not self.aborted():
            self.report("Would left click" if self.dry_run else "Left click")

    def key(self, key: str) -> None:
        if self.aborted():
            return
        key = key.strip().upper()
        if not (len(key) == 1 and key in "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
            raise ValueError("Key must be one letter or digit")
        if not self.dry_run:
            keyboard.press(key.lower())
            try:
                time.sleep(0.06)
            finally:
                keyboard.release(key.lower())
        self.report(("Would press " if self.dry_run else "Pressed ") + key)

    def release(self) -> None:
        self.mouse_up()
