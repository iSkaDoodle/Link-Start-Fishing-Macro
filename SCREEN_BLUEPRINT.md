# Fishing screen blueprint

All coordinates are relative to the captured Roblox client. Safety and focus checks take priority over fishing states. Detection is separate from input. A missing required cue leads to a bounded retry or pause. The initial defaults are broad; calibrate them for the active client.

| State | ROI and visual cue | Priority | Action | Expected outcome | Timeout / retry | Recovery |
| --- | --- | --- | --- | --- | --- | --- |
| Focus / overlay check | Full client; foreground window and large neutral modal | Highest | Release input | Focused, unblocked client | Checked every poll | Pause; user must start again |
| Equip | Roblox hotbar; user-selected digit | Low | Press rod digit | Cast can begin after settle | Once per run | Later unverified cast is handled by retry limit |
| Cast | `cast_point`; no reel track in `reel_roi` | Low | Move and click | Enter wait state | `cast_settle_s`; one click per attempt | If old reel track persists for 2 s, pause |
| Wait | `water_roi` yellow exclamation stem and dot; `reel_roi` dark track and orange strip | Medium | Click on two bite frames; enter reel on first track frame | Reel track appears | `bite_timeout_s`; max `max_consecutive_failures` failures | Retrieve, count failure, retry after `retry_settle_s` |
| Bite | Same ROIs | Medium | Wait for track | Reel track appears | 4 s | Retrieve, count failure, bounded retry |
| Reel | `reel_roi`; dark track, orange progress strip, catch bar, blue-gray fish marker | High | Hold or release mouse from damped tracking | Progress at least 97%, then track disappears and full screen has no modal | `reel_timeout_s`; 10 missing marker frames plus 0.25 s grace; 0.25 s missing catch bar | Release; count early end as failure, pause on unrecognized bar/marker |

`reel_roi` is captured directly while reeling; other states use a full client frame. The reel loop is paced at up to 60 Hz. Coordinates are recalculated from the current client rectangle on each cast. F8 sets the stop event and releases held input immediately. Focus loss, capture failure, and blocking overlays pause input until an explicit new start. A dry run makes the same observations and logs intended actions without sending keys or clicks.
