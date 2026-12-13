from __future__ import annotations

import base64
import tkinter as tk
from tkinter import messagebox

import cv2

from window import Grabber, roblox_client


def select(root: tk.Tk, kind: str, callback) -> tk.Toplevel | None:
    client = roblox_client()
    if client is None:
        messagebox.showerror("Calibration", "Open Roblox first.", parent=root)
        return None
    grabber = Grabber()
    try:
        frame = grabber.grab(client)
    finally:
        grabber.close()
    if frame is None:
        messagebox.showerror("Calibration", "Could not capture Roblox.", parent=root)
        return None
    scale = min(1.0, 1100 / client.w, 700 / client.h)
    width, height = round(client.w * scale), round(client.h * scale)
    preview = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
    ok, png = cv2.imencode(".png", preview)
    if not ok:
        return None
    win = tk.Toplevel(root)
    win.title("Click cast point" if kind == "point" else "Drag around the indicator")
    win.resizable(False, False)
    win.attributes("-topmost", True)
    label = "Click the water point to cast toward." if kind == "point" else "Drag a tight rectangle around the relevant area."
    tk.Label(win, text=label, bg="#222226", fg="#f2eee9", padx=10, pady=8).pack(fill="x")
    canvas = tk.Canvas(win, width=width, height=height, highlightthickness=0)
    canvas.pack()
    photo = tk.PhotoImage(data=base64.b64encode(png.tobytes()).decode("ascii"))
    canvas.image = photo
    canvas.create_image(0, 0, anchor="nw", image=photo)
    start = [0, 0]
    mark = [None]

    def press(event):
        start[:] = [event.x, event.y]
        if mark[0] is not None:
            canvas.delete(mark[0])
        if kind == "point":
            mark[0] = canvas.create_oval(event.x - 5, event.y - 5, event.x + 5, event.y + 5, outline="#ff8d39", width=2)
        else:
            mark[0] = canvas.create_rectangle(event.x, event.y, event.x, event.y, outline="#ff8d39", width=2)

    def move(event):
        if kind == "roi" and mark[0] is not None:
            canvas.coords(mark[0], start[0], start[1], event.x, event.y)

    def release(event):
        x0, y0 = max(0, min(width, start[0])), max(0, min(height, start[1]))
        x1, y1 = max(0, min(width, event.x)), max(0, min(height, event.y))
        if kind == "point":
            callback({"x": x1 / width, "y": y1 / height})
        else:
            left, right = sorted((x0, x1))
            top, bottom = sorted((y0, y1))
            if right - left < 20 or bottom - top < 12:
                messagebox.showwarning("Calibration", "Select a larger area.", parent=win)
                return
            callback({"x": left / width, "y": top / height, "w": (right - left) / width, "h": (bottom - top) / height})
        win.destroy()

    canvas.bind("<ButtonPress-1>", press)
    canvas.bind("<B1-Motion>", move)
    canvas.bind("<ButtonRelease-1>", release)
    return win
