"""Render guide tab: measured Depth Pro 2 speeds on this machine, as a recommendation table.

Numbers come from a benchmark on the RTX 5090 (32 GB) in this workstation: two chunks of real
footage per setting, any setting whose first chunk took over 3 minutes counted as too slow.
Totals = chunks x time per chunk + startup (model load + focal length estimate).
"""

from __future__ import annotations

import math

STARTUP_S = 15.0  # model load + focal-length estimate at the start of a render

# (model, resolution label, width, height) -> {chunk: (frames/s, peak VRAM GB) or None}
BENCH = [
    ("H+", "HD / 2K", "1920x1080 - 2048x1080", {4: (2.305, 11.2), 8: (1.521, 13.4)}),
    ("H+", "1440p", "2560x1440", {4: (0.893, 16.0), 8: (0.590, 18.7)}),
    ("H+", "4K UHD", "3840x2160", {4: (0.194, 29.7), 8: None}),
    ("L", "HD / 2K", "1920x1080 - 2048x1080", {4: (4.149, 7.3), 8: (2.711, 7.9)}),
    ("L", "1440p", "2560x1440", {4: (1.614, 11.8), 8: (0.989, 15.0)}),
    ("L", "4K UHD", "3840x2160", {4: (0.369, 25.9), 8: (0.037, 31.0)}),
]
OVERLAP = {4: 1, 8: 2}

# How each setting rates as something to submit
RATING = {
    ("H+", "HD / 2K", 8): "best",
    ("H+", "HD / 2K", 4): "good",
    ("L", "HD / 2K", 4): "good",
    ("L", "HD / 2K", 8): "good",
    ("H+", "1440p", 4): "ok",
    ("H+", "1440p", 8): "ok",
    ("L", "1440p", 4): "ok",
    ("L", "1440p", 8): "ok",
    ("H+", "4K UHD", 4): "slow",
    ("L", "4K UHD", 4): "slow",
    ("H+", "4K UHD", 8): "no",
    ("L", "4K UHD", 8): "no",
}
RATING_TEXT = {
    "best": "Recommended",
    "good": "Good",
    "ok": "OK - slower",
    "slow": "Slow - close other GPU apps",
    "no": "Not practical",
}


def fmt(seconds: float) -> str:
    if seconds < 10:
        return f"{seconds:.1f} s"
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds} s"
    m, s = divmod(seconds, 60)
    if m < 60:
        return f"{m} min {s:02d} s"
    h, m = divmod(m, 60)
    return f"{h} h {m:02d} min"


def chunks_for(frames: int, window: int) -> int:
    step = window - OVERLAP[window]
    return 1 if frames <= window else 1 + math.ceil((frames - window) / step)


def estimate(fps_rate: float, frames: int, window: int) -> tuple[float, int, float, float]:
    """(seconds per chunk, chunks, depth seconds, total seconds incl. startup)."""
    step = window - OVERLAP[window]
    per_chunk = step / fps_rate
    n = chunks_for(frames, window)
    depth = n * per_chunk
    return per_chunk, n, depth, depth + STARTUP_S
