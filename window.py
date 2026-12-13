from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass

import mss
import numpy as np

user32 = ctypes.windll.user32
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetClientRect.restype = wintypes.BOOL
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.ClientToScreen.restype = wintypes.BOOL
user32.GetForegroundWindow.restype = wintypes.HWND
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL


@dataclass(frozen=True)
class Client:
    hwnd: int
    x: int
    y: int
    w: int
    h: int


def _windows() -> list[int]:
    found: list[int] = []

    @WNDENUMPROC
    def callback(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            if "Roblox" in buf.value:
                found.append(int(hwnd))
        return True

    user32.EnumWindows(callback, 0)
    return found


def roblox_client() -> Client | None:
    for hwnd in _windows():
        rect = wintypes.RECT()
        point = wintypes.POINT(0, 0)
        if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
            continue
        if not user32.ClientToScreen(hwnd, ctypes.byref(point)):
            continue
        w, h = rect.right - rect.left, rect.bottom - rect.top
        if w >= 320 and h >= 240 and not user32.IsIconic(hwnd):
            return Client(hwnd, point.x, point.y, w, h)
    return None


def focused(client: Client) -> bool:
    return int(user32.GetForegroundWindow()) == client.hwnd


class Grabber:
    def __init__(self) -> None:
        self._mss = mss.mss()

    def grab(self, client: Client) -> np.ndarray | None:
        return self._grab(client.x, client.y, client.w, client.h, raw_bgra=False)

    def grab_roi(self, client: Client, roi: dict) -> np.ndarray | None:
        left = max(0, min(client.w - 1, round(float(roi["x"]) * client.w)))
        top = max(0, min(client.h - 1, round(float(roi["y"]) * client.h)))
        right = max(left + 1, min(client.w, round((float(roi["x"]) + float(roi["w"])) * client.w)))
        bottom = max(top + 1, min(client.h, round((float(roi["y"]) + float(roi["h"])) * client.h)))
        return self._grab(client.x + left, client.y + top, right - left, bottom - top, raw_bgra=True)

    def _grab(self, x: int, y: int, w: int, h: int, raw_bgra: bool) -> np.ndarray | None:
        try:
            shot = self._mss.grab({"left": x, "top": y, "width": w, "height": h})
            pixels = np.asarray(shot)
            return pixels if raw_bgra else np.ascontiguousarray(pixels[:, :, :3])
        except Exception:
            return None

    def close(self) -> None:
        self._mss.close()
