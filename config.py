"""Fishing-only settings. User changes live in the ignored config.json."""
from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

PATH = Path(__file__).with_name("config.json")
DEFAULT = {
    "rod_key": "3",
    "cast_settle_s": 1.0,
    "bite_timeout_s": 20.0,
    "reel_timeout_s": 60.0,
    "fish_tolerance_px": 7,
    "fish_kp": 1.0,
    "fish_kd": 2.0,
    "fish_kf": 1.0,
    "fish_deadband_px": 4,
    "reel_end_debounce_s": 0.12,
    "retry_settle_s": 0.3,
    "max_consecutive_failures": 5,
    "dry_run": False,
    "topmost": True,
    "webhook_url": "",
    "notify_session_summary": True,
    "notify_rare_catches": True,
    "notify_alerts": True,
    "include_screenshot": False,
    "water_roi": {"x": 0.08, "y": 0.15, "w": 0.84, "h": 0.60},
    "reel_roi": {"x": 0.20, "y": 0.62, "w": 0.60, "h": 0.24},
    "cast_point": {"x": 0.50, "y": 0.44},
    "calibrated": {"cast_point": False, "water_roi": False, "reel_roi": False},
}


def validate(value: dict) -> dict:
    cfg = deepcopy(DEFAULT)
    for key, default in DEFAULT.items():
        if key in value:
            if type(value[key]) is not type(default):
                raise ValueError(f"Invalid type for {key}")
            cfg[key] = value[key]
    if len(cfg["rod_key"]) != 1 or cfg["rod_key"] not in "0123456789":
        raise ValueError("rod_key must be one hotbar digit")
    from discord_webhook import valid_webhook_url
    if not valid_webhook_url(cfg["webhook_url"]):
        raise ValueError("webhook_url must be a Discord HTTPS webhook URL or blank")
    bounds = {
        "cast_settle_s": (0.1, 10), "bite_timeout_s": (5, 600),
        "reel_timeout_s": (3, 120), "fish_tolerance_px": (1, 100),
        "fish_kp": (0.1, 5), "fish_kd": (0, 8), "fish_kf": (0, 8),
        "fish_deadband_px": (1, 30), "reel_end_debounce_s": (0.1, 0.15),
        "retry_settle_s": (0.1, 5), "max_consecutive_failures": (1, 100),
    }
    for key, (low, high) in bounds.items():
        if not low <= cfg[key] <= high:
            raise ValueError(f"{key} must be between {low} and {high}")
    for key in ("water_roi", "reel_roi"):
        roi = cfg[key]
        if set(roi) != {"x", "y", "w", "h"} or any(type(v) not in (int, float) for v in roi.values()):
            raise ValueError(f"Invalid {key}")
        if not (0 <= roi["x"] < 1 and 0 <= roi["y"] < 1 and
                0 < roi["w"] <= 1 - roi["x"] and 0 < roi["h"] <= 1 - roi["y"]):
            raise ValueError(f"{key} must fit inside the client")
    point = cfg["cast_point"]
    if set(point) != {"x", "y"} or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in point.values()):
        raise ValueError("cast_point must be inside the client")
    markers = cfg["calibrated"]
    if set(markers) != {"cast_point", "water_roi", "reel_roi"} or any(type(v) is not bool for v in markers.values()):
        raise ValueError("calibrated must contain boolean flags for all three areas")
    return cfg


def load() -> dict:
    if not PATH.exists():
        return deepcopy(DEFAULT)
    return validate(json.loads(PATH.read_text(encoding="utf-8")))


def save(value: dict) -> None:
    cfg = validate(value)
    temp = PATH.with_suffix(".json.tmp")
    temp.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    temp.replace(PATH)
