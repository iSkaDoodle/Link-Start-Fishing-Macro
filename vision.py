from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from config import DEFAULT




@dataclass(frozen=True)
class ReelBar:
    cursor_x: int
    target_x: int | None
    width: int
    progress: float = 0.0


@dataclass(frozen=True)
class FishingObservation:
    bite: bool
    bite_source: str
    reel: ReelBar | None
    reel_source: str
    track: bool = False


def crop(frame: np.ndarray, roi: dict) -> tuple[np.ndarray, int, int]:
    h, w = frame.shape[:2]
    x = max(0, min(w - 1, round(float(roi["x"]) * w)))
    y = max(0, min(h - 1, round(float(roi["y"]) * h)))
    right = max(x + 1, min(w, round((float(roi["x"]) + float(roi["w"])) * w)))
    bottom = max(y + 1, min(h, round((float(roi["y"]) + float(roi["h"])) * h)))
    return frame[y:bottom, x:right], x, y


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    padded = np.pad(mask.astype(np.int8), (1, 1))
    change = np.diff(padded)
    return list(zip(np.where(change == 1)[0].tolist(), np.where(change == -1)[0].tolist()))




def bite_indicator(image: np.ndarray) -> bool:
    """Detect a yellow exclamation stem and its separate dot over water."""
    if image is None or image.shape[0] < 20 or image.shape[1] < 20:
        return False
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    yellow = cv2.inRange(hsv, (17, 140, 155), (40, 255, 255))
    count, _, stats, _ = cv2.connectedComponentsWithStats(yellow)
    scale = max(0.5, image.shape[1] / 1000)
    components = [tuple(map(int, stats[i])) for i in range(1, count)]
    for x, y, w, h, area in components:
        if not (25 * scale * scale <= area <= 220 * scale * scale and 8 * scale <= h <= 28 * scale and .25 <= w / h <= .8):
            continue
        for dx, dy, dw, dh, dot_area in components:
            gap = dy - (y + h)
            if 0 <= gap <= 8 * scale and 2 * scale <= dh <= h * .75 and dot_area >= 10 * scale * scale:
                if abs((dx + dw / 2) - (x + w / 2)) <= max(w, dw) * .6:
                    return True
    return False


def _reel_scan(image: np.ndarray) -> tuple[np.ndarray, int, np.ndarray, float] | None:
    """Locate the dark track and orange progress strip inside the calibrated ROI."""
    if image is None or image.shape[0] < 30 or image.shape[1] < 120:
        return None
    image = image[:, :, :3]  # BGRA mss captures remain a view, without a conversion copy.
    h, w = image.shape[:2]
    # A few rows around the middle of the track reject the vertical flare
    # that appears while holding the mouse button.
    dark = image[:, round(w * .08):round(w * .92)].max(axis=2) < 75
    lo, hi = round(h * .16), round(h * .84)
    candidates = np.flatnonzero(dark[lo:hi].mean(axis=1) > .48) + lo
    if len(candidates) < 4:
        return None
    track_y = int(np.median(candidates))
    b, g, r = image[round(h * .58):, :, 0], image[round(h * .58):, :, 1], image[round(h * .58):, :, 2]
    orange = (r > 105) & (r > g * 1.2) & (g > b * 1.2) & (g > 55)
    orange_counts = orange.sum(axis=1)
    if orange_counts.max(initial=0) < max(18, w * .08):
        return None
    progress_row = round(h * .58) + int(orange_counts.argmax())
    fill = orange[int(orange_counts.argmax())]
    fill_x = np.flatnonzero(fill)
    progress_pixels = (image[progress_row].max(axis=1) < 100) | fill
    joined = cv2.morphologyEx((progress_pixels.astype(np.uint8) * 255).reshape(1, -1),
                              cv2.MORPH_CLOSE, np.ones((1, max(7, round(w * .07))), np.uint8))[0] > 0
    containers = [(a, b) for a, b in _runs(joined)
                  if a <= fill_x[0] and fill_x[-1] < b and w * .30 <= b - a <= w * .90]
    progress = 0.0
    if containers:
        left, right = max(containers, key=lambda pair: pair[1] - pair[0])
        progress = min(1.0, (fill_x[-1] - left + 1) / (right - left))
    row = np.mean(image[max(0, track_y - 2):min(h, track_y + 3)], axis=0)
    if (row[round(w * .08):round(w * .92)].max(axis=1) < 75).mean() < .20:
        return None
    return row, track_y, image, progress


def reel_track(image: np.ndarray) -> bool:
    return _reel_scan(image) is not None


def reel_bar(image: np.ndarray) -> ReelBar | None:
    """Find the catch bar's horizontal core and fish marker on a 1D scanline."""
    scan = _reel_scan(image)
    if scan is None:
        return None
    return _reel_bar_from_scan(scan)


def observe_reel(image: np.ndarray) -> tuple[bool, ReelBar | None]:
    """Return track presence and positions from one scan of the reel ROI."""
    scan = _reel_scan(image)
    return (False, None) if scan is None else (True, _reel_bar_from_scan(scan))


def _reel_bar_from_scan(scan: tuple[np.ndarray, int, np.ndarray, float]) -> ReelBar | None:
    row, track_y, image, progress = scan
    w = len(row)
    blue, green, red = row[:, 0], row[:, 1], row[:, 2]
    white = (np.minimum(np.minimum(blue, green), red) > 160) & ((np.maximum(np.maximum(blue, green), red) - np.minimum(np.minimum(blue, green), red)) < 65)
    brown = (red >= 72) & (red <= 175) & (red - blue >= 12) & (green >= 45) & (green <= 150)
    bar_mask = cv2.morphologyEx(((white | brown).astype(np.uint8) * 255).reshape(1, -1), cv2.MORPH_CLOSE, np.ones((1, max(7, round(w * .027))), np.uint8))[0] > 0
    runs = [(a, b) for a, b in _runs(bar_mask) if w * .08 <= b - a <= w * .56]
    if not runs:
        return None
    bar_left, bar_right = max(runs, key=lambda pair: pair[1] - pair[0])
    bar_left = max(bar_left, round(w * .03))
    bar_right = min(bar_right, round(w * .97))
    if bar_right - bar_left < w * .08:
        return None
    # The fish marker can be hidden on the center row by the bright catch bar.
    # Its blue-gray column is often still visible a few rows above or below.
    band = image[max(0, track_y - 9):min(image.shape[0], track_y + 9)].astype(np.int16)
    bb, gg, rr = band[:, :, 0], band[:, :, 1], band[:, :, 2]
    blue_gray = (bb - rr >= 12) & (bb >= 45) & (bb <= 160) & (gg >= 35) & (rr <= 135)
    scores = blue_gray.sum(axis=0)
    fish_mask = scores >= max(3, round(band.shape[0] * .28))
    markers = [(a, b) for a, b in _runs(fish_mask) if 3 <= b - a <= max(15, w * .045) and w * .04 < a < w * .96]
    target_x = None
    if markers:
        fish_left, fish_right = max(markers, key=lambda pair: int(scores[pair[0]:pair[1]].sum()))
        target_x = round((fish_left + fish_right) / 2)
    return ReelBar(round((bar_left + bar_right) / 2), target_x, bar_right - bar_left, progress)


def blocking_overlay(frame: np.ndarray) -> bool:
    """Recognize a large neutral modal over a dimmed game, not ordinary HUD."""
    if frame is None or frame.shape[0] < 240 or frame.shape[1] < 320:
        return False
    h, w = frame.shape[:2]
    center = frame[round(h * .29):round(h * .70), round(w * .30):round(w * .70)]
    hsv = cv2.cvtColor(center, cv2.COLOR_BGR2HSV)
    neutral_panel = ((hsv[:, :, 1] < 40) & (hsv[:, :, 2] > 80)).mean()
    corners = [frame[:round(h * .18), :round(w * .18)], frame[:round(h * .18), -round(w * .18):],
               frame[-round(h * .18):, :round(w * .18)], frame[-round(h * .18):, -round(w * .18):]]
    dim = sum(float(np.mean(c)) for c in corners) / 4
    return neutral_panel > .65 and dim < 95


def observe_fishing(frame: np.ndarray, config: dict) -> FishingObservation:
    """Use calibration first, then the broad reference regions if a cue is missed."""
    selected_water, _, _ = crop(frame, config["water_roi"])
    selected_reel, _, _ = crop(frame, config["reel_roi"])
    bite = bite_indicator(selected_water)
    bite_source = "selected" if bite else "none"
    if not bite:
        broad_water, _, _ = crop(frame, DEFAULT["water_roi"])
        bite = bite_indicator(broad_water)
        if bite:
            bite_source = "broad fallback"
    track, reel = observe_reel(selected_reel)
    reel_source = "selected" if reel is not None else "none"
    if reel is None:
        broad_reel, _, _ = crop(frame, DEFAULT["reel_roi"])
        reel = reel_bar(broad_reel)
        if reel is not None:
            reel_source = "broad fallback"
            track = True
    return FishingObservation(bite, bite_source, reel, reel_source, track)
