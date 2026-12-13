# Link Start Fishing Macro

A Windows desktop helper for a Roblox fishing minigame. It captures the Roblox client, watches for a bite and reel track, and steers the catch bar toward the fish marker. It pauses on focus loss, capture failure, blocking popups, or unrecognized reel cues. Live input is enabled by default; turn on **Test Mode (Dry Run)** to inspect intended actions without sending mouse or keyboard input.

## Requirements and installation

- Windows 10 or 11, Python 3.11+, a desktop Roblox client, and a rod in a numbered hotbar slot.
- Keep Roblox visible at a stable size while calibrating. The macro needs permission to register global hotkeys and send input.

```powershell
cd fishing-macro-release
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item config.example.json config.json
python main.py
```

`config.json` is optional; the app uses the same defaults if it is absent. It is ignored by Git. The Tkinter panel is included with standard Windows Python installations.

## Configure and use

1. On **Dashboard**, set the rod hotbar slot. In Roblox, position the character for fishing.
2. Use **Cast Point**, **Bite Area**, and **Reel Track** in the calibration card. Each area shows **✓** after calibration or **•** when unset. The bite area should cover possible bobber positions. The reel area must contain the full dark track and orange progress strip.
3. Press **F9** for Screen Check on idle, bite, and reel screens. Confirm it reports the expected cues. Check recorded examples and unknown screens before live unattended use.
4. Press **F7** to start. If the panel has focus, it gives you three seconds to focus Roblox. Press **F8** to stop and release held mouse input. A pause requires a new explicit start.
5. **Test Mode** is optional and off by default. Turn it on for a dry run, then save. Turn it off and save again when ready for live input. The dashboard shows **DRY RUN ACTIVE** or **LIVE INPUT ENABLED**.
6. On **Discord Alerts**, optionally enter a webhook URL and choose notification types. **Test Webhook** sends a simple connection notice. Enter the fish or item name and optional rarity to **Report Notable Catch** after a confirmed catch; the macro does not infer names from the screen. Opening the panel during a live run takes focus from Roblox and pauses it.
7. Use **Advanced Tuning** for timers and reel tracking. **Restore Defaults** resets only those tuning values. **Save Settings** stays available below every tab.
8. Click **Mini** to shrink the panel to a small status and Start/Stop HUD; click **Expand** to return to the full tabs. F7, F8, and F9 remain available globally in either view.

The panel shows state, pause reason, catches, attempts, and failed attempts. Screen Check never sends input. The macro will stop after five consecutive failed attempts by default.

## Settings

`config.example.json` documents the defaults. All ROIs and the cast point use coordinates normalized to the Roblox client: `x` and `y` start at the upper left, and ROI `w` and `h` are fractions of the client size. Recalibrate after changing game layout or UI scale.

| Setting | Purpose | Default |
| --- | --- | --- |
| `rod_key` | Rod hotbar digit | `3` |
| `dry_run` | Log actions without input when Test Mode is on | `false` |
| `cast_settle_s` | Wait after equipping | `1.0` |
| `bite_timeout_s` | Wait before retrieving and retrying | `20.0` |
| `reel_timeout_s` | Limit one reel attempt | `60.0` |
| `retry_settle_s` | Delay before a retry | `0.3` |
| `max_consecutive_failures` | Pause after repeated failures | `5` |
| `fish_tolerance_px`, `fish_deadband_px` | Steering margin and center pulse band | `7`, `4` |
| `fish_kp`, `fish_kd`, `fish_kf` | Gain, catch-bar damping, fish lead | `1.0`, `2.0`, `1.0` |
| `reel_end_debounce_s` | Confirm vanished reel track | `0.12` |
| `topmost` | Keep the control panel above other windows | `true` |
| `webhook_url` | Discord HTTPS webhook destination; blank disables notices | `""` |
| `notify_session_summary` | Start, stop and pause summaries | `true` |
| `notify_rare_catches` | Enable manually reported notable catches | `true` |
| `notify_alerts` | Warnings requiring user attention | `true` |
| `include_screenshot` | Attach a raw client image to alerts/notable catches | `false` |

The detector was tuned against specific recorded game screens. Game updates, display scaling, and overlays can change its behavior. Review Screen Check and dry-run output after any such change. See [SCREEN_BLUEPRINT.md](SCREEN_BLUEPRINT.md) for detection and recovery details.

Discord delivery is best effort. A blank or unreachable URL produces a short status warning and never blocks the capture loop. Session embeds show duration, casts, catches, and success rate. Screenshots, when enabled, contain the raw Roblox client image without debug drawings; review what is visible in the game before enabling them.
Inventory and bait alerts are not available because this release does not detect those screens; safety alerts cover focus, disconnect/popups, capture trouble, and repeated failures.

## Disclaimer

For educational and personal automation experimentation. You are responsible for following Roblox and game-specific rules. Use it at your own risk; automated input may be restricted or detected.

## Author & Credits

Developed by [iSkaDoodle](https://github.com/iSkaDoodle). Licensed under the [MIT License](LICENSE).
