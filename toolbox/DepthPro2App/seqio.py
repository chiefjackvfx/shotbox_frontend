"""EXR sequence detection, reading (with colourspace conversion) and depth writing."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
import PyOpenColorIO as ocio

EXR_EXT = ".exr"
#: Depth written to EXR where the model says "infinitely far" (sky); inf breaks filters/defocus.
SKY_DEPTH_M = 100000.0

DEFAULT_COLOURSPACE = "ACEScg"
STUDIO_CONFIG = "studio-config-v4.0.0_aces-v2.0_ocio-v2.5"
SRGB_TEXTURE = "sRGB Encoded Rec.709 (sRGB)"
SRGB_DISPLAY = "sRGB - Display"
LEGACY_COLOURSPACES = {
    "Linear Rec.709": ("lin_rec709", "linear"),
    "sRGB (encoded)": ("srgb_tx", "sRGB"),
    "ARRI LogC3 (EI800)": ("AlexaV3LogC",),
    "ARRI LogC4": ("ARRILogC4",),
}


@lru_cache(maxsize=1)
def _studio_config() -> ocio.Config:
    return ocio.Config.CreateFromBuiltinConfig(STUDIO_CONFIG)


@lru_cache(maxsize=1)
def colour_config() -> ocio.Config:
    """Load the project's OCIO config when supplied, otherwise use ACES Studio."""
    path = os.environ.get("OCIO")
    if not path:
        return _studio_config()
    config = ocio.Config.CreateFromFile(os.path.expanduser(path))
    config.validate()
    return config


def find_colourspace(name: str) -> str:
    config = colour_config()
    canonical = config.getCanonicalName(name)
    if canonical:
        return canonical
    for alias in LEGACY_COLOURSPACES.get(name, ()):
        canonical = config.getCanonicalName(alias)
        if canonical:
            return canonical
    return ""


def colourspaces() -> list[str]:
    return sorted(colour_config().getColorSpaceNames(),
                  key=lambda name: (name != DEFAULT_COLOURSPACE, name.casefold()))


def resolve_colourspace(name: str) -> str:
    """Resolve a saved name or alias to an active menu entry."""
    names = colourspaces()
    config = colour_config()
    for candidate in (find_colourspace(name), config.getCanonicalName(DEFAULT_COLOURSPACE),
                      config.getCanonicalName("scene_linear")):
        if candidate in names:
            return candidate
    return names[0]


@lru_cache(maxsize=128)
def _srgb_processor(name: str):
    config = colour_config()
    source = config.getColorSpace(name)
    if source.isData():
        return None
    display = source.getReferenceSpaceType() == ocio.REFERENCE_SPACE_DISPLAY
    target = SRGB_DISPLAY if display else SRGB_TEXTURE
    aliases = (target,) if display else (target, "srgb_tx", "sRGB")
    destination = next((name for name in aliases if config.getColorSpace(name)), None)
    if destination is None:
        processor = ocio.Config.GetProcessorFromConfigs(config, name, _studio_config(), target)
    else:
        processor = config.getProcessor(name, destination)
    return processor.getDefaultCPUProcessor()


_FRAME_RE = re.compile(r"^(?P<prefix>.*?)(?P<num>\d+)(?P<ext>\.exr)$", re.IGNORECASE)


@dataclass
class ExrSequence:
    folder: Path
    prefix: str  # e.g. "plate." or "plate_v001_"
    ext: str
    padding: int
    frames: dict[int, Path] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return str(self.folder / f"{self.prefix}{'#' * self.padding}{self.ext}").casefold()

    @property
    def numbers(self) -> list[int]:
        return sorted(self.frames)

    @property
    def stem(self) -> str:
        """Base name for outputs: prefix without trailing separators ("plate." -> "plate")."""
        return self.prefix.rstrip("._- ") or self.folder.name

    @property
    def label(self) -> str:
        n = self.numbers
        gaps = (n[-1] - n[0] + 1) - len(n)
        gap_txt = f", {gaps} missing" if gaps else ""
        return (f"{self.prefix}{'#' * self.padding}{self.ext}  [{n[0]}-{n[-1]}] "
                f"({len(n)} fr{gap_txt})")

    def paths(self) -> list[tuple[int, Path]]:
        return [(i, self.frames[i]) for i in self.numbers]


def find_sequences(paths: list[Path]) -> list[ExrSequence]:
    """Group EXR files into sequences. A dropped frame pulls in its whole sequence."""
    seqs: dict[str, ExrSequence] = {}
    scanned: set[Path] = set()
    for p in paths:
        m = _FRAME_RE.match(p.name)
        folder = p.parent
        if not m:
            # Single un-numbered EXR: treat as a one-frame "sequence".
            s = ExrSequence(folder, p.stem, p.suffix, 0, {0: p})
            seqs.setdefault(str(p).casefold(), s)
            continue
        if folder in scanned:
            continue
        scanned.add(folder)
        for f in sorted(folder.iterdir()):
            fm = _FRAME_RE.match(f.name)
            if not fm or not f.is_file():
                continue
            pad = len(fm["num"])
            s = ExrSequence(folder, fm["prefix"], fm["ext"], pad)
            s = seqs.setdefault(s.key, s)
            s.frames[int(fm["num"])] = f
    # Only keep sequences that contain one of the dropped files (a folder may hold several).
    wanted = {p.resolve() for p in paths}
    return [s for s in seqs.values() if wanted & {f.resolve() for f in s.frames.values()}]


def _pick_rgb(channels: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    names = list(channels)
    for layer in ("", "rgba.", "rgb.", "beauty.", "Beauty."):
        if all(f"{layer}{c}" in channels for c in "RGB"):
            return tuple(channels[f"{layer}{c}"].pixels for c in "RGB")
    for n in names:  # any "<layer>.R/G/B"
        if n.endswith(".R"):
            base = n[:-1]
            if f"{base}G" in channels and f"{base}B" in channels:
                return tuple(channels[f"{base}{c}"].pixels for c in "RGB")
    if "Y" in channels:
        y = channels["Y"].pixels
        return y, y, y
    raise ValueError(f"no R/G/B channels found (channels: {', '.join(names[:12])})")


def read_exr_rgb(path: Path) -> tuple[np.ndarray, dict]:
    """Linear float32 (H, W, 3) over the display window, plus the header."""
    import OpenEXR

    f = OpenEXR.File(str(path), separate_channels=True)
    part = f.parts[0]
    header = part.header
    r, g, b = _pick_rgb(part.channels)
    rgb = np.stack([r, g, b], axis=-1).astype(np.float32, copy=False)
    (dx0, dy0), (dx1, dy1) = (tuple(v) for v in header["dataWindow"])
    (wx0, wy0), (wx1, wy1) = (tuple(v) for v in header.get("displayWindow", header["dataWindow"]))
    if (dx0, dy0, dx1, dy1) != (wx0, wy0, wx1, wy1):
        canvas = np.zeros((wy1 - wy0 + 1, wx1 - wx0 + 1, 3), np.float32)
        # Intersect data window with display window and paste.
        x0, y0, x1, y1 = max(dx0, wx0), max(dy0, wy0), min(dx1, wx1), min(dy1, wy1)
        if x1 >= x0 and y1 >= y0:
            canvas[y0 - wy0:y1 - wy0 + 1, x0 - wx0:x1 - wx0 + 1] = \
                rgb[y0 - dy0:y1 - dy0 + 1, x0 - dx0:x1 - dx0 + 1]
        rgb = canvas
    return rgb, header


def to_display_uint8(rgb: np.ndarray, colourspace: str) -> np.ndarray:
    """Transform an EXR source into sRGB uint8 pixels for preview and inference."""
    name = find_colourspace(colourspace) if colourspace else resolve_colourspace("")
    if not name:
        raise ValueError(f"Colourspace {colourspace!r} is unavailable in the active OCIO config.")
    pixels = np.array(rgb, dtype=np.float32, copy=True, order="C")
    np.nan_to_num(pixels, copy=False, nan=0.0, posinf=1.0, neginf=0.0)
    processor = _srgb_processor(name)
    if processor is not None:
        processor.applyRGB(pixels)
    return (np.clip(pixels, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)


def rgb8_to_display_uint8(rgb: np.ndarray, colourspace: str) -> np.ndarray:
    """Convert decoded 8-bit RGB from its selected input colourspace to sRGB."""
    srgb = find_colourspace("sRGB (encoded)")
    if not colourspace or (srgb and find_colourspace(colourspace) == srgb):
        return rgb
    return to_display_uint8(rgb.astype(np.float32) / 255.0, colourspace)


def read_arriraw_rgb(path: Path, frame: int, colourspace: str) -> np.ndarray:
    """Debayer one ARRIRAW frame with Nuke, then convert it for inference and preview."""
    from nuke_metadata import decoder

    return to_display_uint8(decoder.read_frame(path, frame), colourspace)


def parse_fps(text) -> float:
    """'23.976' -> exactly 24000/1001 (and 29.97, 47.952, 59.94, 119.88); else float(text)."""
    exact = {"23.976": 24000 / 1001, "23.98": 24000 / 1001, "29.97": 30000 / 1001,
             "47.952": 48000 / 1001, "59.94": 60000 / 1001, "119.88": 120000 / 1001}
    t = str(text).strip()
    return exact.get(t, float(t))


def fps_label(rate) -> str:
    """23.976 / 29.97 / 25 ... from an exact fraction or float."""
    from fractions import Fraction

    if rate is None:
        return "?"
    fr = Fraction(rate).limit_denominator(1001)
    named = {Fraction(24000, 1001): "23.976", Fraction(30000, 1001): "29.97",
             Fraction(48000, 1001): "47.952", Fraction(60000, 1001): "59.94",
             Fraction(120000, 1001): "119.88"}
    if fr in named:
        return named[fr]
    if fr.denominator == 1:
        return str(fr.numerator)
    return f"{float(fr):.3f}".rstrip("0").rstrip(".")


def write_depth_exr(path: Path, depth_m: np.ndarray, focal_px: float, src_header: dict | None):
    """Float32 metric depth (metres) in channel Z; sky/infinite clamped to SKY_DEPTH_M."""
    import OpenEXR

    z = np.nan_to_num(depth_m.astype(np.float32), nan=SKY_DEPTH_M, posinf=SKY_DEPTH_M)
    z = np.minimum(z, SKY_DEPTH_M)
    z = np.ascontiguousarray(z)  # OpenEXR's writer mishandles strided numpy views
    header = {
        "compression": OpenEXR.ZIP_COMPRESSION,
        "type": OpenEXR.scanlineimage,
        "depthpro2_focal_px": float(focal_px),
        "depthpro2_units": "metres (Z = distance along view axis)",
    }
    if src_header is not None and "displayWindow" in src_header:
        # Keep the plate's display window origin so it lines up in comp.
        (wx0, wy0), (wx1, wy1) = (tuple(int(v) for v in w) for w in src_header["displayWindow"])
        win = (np.array([wx0, wy0], np.int32), np.array([wx1, wy1], np.int32))
        header["displayWindow"] = win
        header["dataWindow"] = win
        if "pixelAspectRatio" in src_header:
            header["pixelAspectRatio"] = float(src_header["pixelAspectRatio"])
    OpenEXR.File(header, {"Z": z}).write(str(path))
