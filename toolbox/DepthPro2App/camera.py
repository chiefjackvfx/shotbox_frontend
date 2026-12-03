"""Focal length in mm + filmback (sensor) estimate for the _info.txt files.

Depth Pro 2 measures the field of view, i.e. focal length in PIXELS. Millimetres need a filmback:
    focal_mm = focal_px * filmback_width_mm / image_width_px
The filmback comes from camera metadata when the file has it; otherwise a stated assumption.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

FULL_FRAME_DIAG = math.hypot(36.0, 24.0)  # 43.27 mm, the "35 mm equivalent" reference
DEFAULT_FILMBACK = ("Super 35", 24.89)  # used when the file has no camera data

# Same view on other filmbacks (horizontal aperture, mm)
COMMON_FILMBACKS = [
    ("Full frame / VistaVision", 36.00),
    ("ARRI Alexa LF (open gate)", 36.70),
    ("ARRI Alexa Mini (open gate)", 28.25),
    ("ARRI Alexa 35 (open gate)", 27.99),
    ("Super 35 (3-perf / 4-perf)", 24.89),
    ("APS-C (Sony / Nikon)", 23.50),
    ("Micro Four Thirds", 17.30),
    ('1" type', 13.20),
]


@dataclass
class CameraInfo:
    make: str = ""
    model: str = ""
    lens: str = ""
    lens_focal_mm: float | None = None  # real focal length from metadata
    equiv_35mm: float | None = None  # 35 mm-equivalent focal from metadata
    sensor_w_mm: float | None = None  # filmback width covering the whole image
    sensor_source: str = ""
    notes: list[str] = field(default_factory=list)
    colourspace: str = ""
    codec: str = ""
    frame_size: tuple[int, int] = (0, 0)
    first_frame: int = 0
    frame_count: int = 0
    fps: float | None = None

    @property
    def is_arriraw(self) -> bool:
        return self.codec.lower().startswith("arriraw") and self.frame_count > 0 and all(self.frame_size)

    @property
    def name(self) -> str:
        make = self.make.strip()
        model = self.model.strip()
        if make and model.lower().startswith(make.lower()):
            make = ""
        return " ".join(x for x in (make, model) if x)


def _num(v) -> float | None:
    try:
        f = float(v)
        return f if math.isfinite(f) and f > 0 else None
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _measurement(value) -> float | None:
    """Read a number, allowing a unit suffix such as '35.00 mm'."""
    match = re.match(r"^\s*(\d+(?:\.\d+)?)\b", str(value))
    return _num(value) or (_num(match[1]) if match else None)


def _arri_colourspace(transfer: str, primaries: str = "") -> str:
    transfer = re.sub(r"[^a-z0-9]", "", transfer.lower())
    gamut = re.sub(r"[^a-z0-9]", "", primaries.lower())
    if transfer in {"logc3", "arrilogc3", "alexav3logc"} and gamut in {"", "awg3", "arriwidegamut3"}:
        return "ARRI LogC3 (EI800)"
    if transfer in {"logc4", "arrilogc4"} and gamut in {"", "awg4", "arriwidegamut4"}:
        return "ARRI LogC4"
    return ""


def _nuke_clip_metadata(path: Path) -> CameraInfo:
    """Use an installed Nuke ARRI reader for MXF metadata absent from PyAV."""
    from nuke_metadata import decoder

    try:
        tags = decoder.probe(path)
    except (OSError, RuntimeError) as exc:
        return CameraInfo(notes=[str(exc)])

    cam = CameraInfo(
        model=tags["camera/camera_model"],
        lens=tags["optic/lens_device/model"],
        lens_focal_mm=(_measurement(tags["optic/lens_state/effective_focal_length"])
                       or _measurement(tags["optic/lens_state/focal_length"])),
        colourspace=_arri_colourspace(tags["processing/scene_color_encoding/transfer_curve"],
                                      tags["processing/scene_color_encoding/color_primary_set"]),
        codec=tags["recording/clip/codec"],
        frame_size=(tags["width"], tags["height"]),
        first_frame=tags["first"],
        frame_count=max(0, tags["last"] - tags["first"] + 1),
        fps=_measurement(tags["recording/project_rate/timebase"]),
    )
    pitch = _measurement(tags["sensor/pixel_pitch"])
    if pitch and tags["width"] > 0:
        cam.sensor_w_mm = pitch * tags["width"] / 1000
        cam.sensor_source = "ARRI metadata: photosite pitch and active image width"
    else:
        cam.sensor_w_mm = _measurement(tags["sensor/sensor_dimensions"])
        if cam.sensor_w_mm:
            cam.sensor_source = "ARRI metadata: sensor dimensions"
    return cam


def _from_crop(cam: CameraInfo, w: int, h: int, what: str):
    """Real focal + 35 mm-equivalent -> crop factor -> filmback (diagonal convention)."""
    if cam.sensor_w_mm or not (cam.lens_focal_mm and cam.equiv_35mm):
        return
    crop = cam.equiv_35mm / cam.lens_focal_mm
    if 0.3 < crop < 15:
        diag = FULL_FRAME_DIAG / crop
        cam.sensor_w_mm = diag * w / math.hypot(w, h)
        cam.sensor_source = (f"{what}: {cam.lens_focal_mm:g} mm lens = {cam.equiv_35mm:g} mm "
                             f"full-frame equivalent (crop factor {crop:.2f})")


def from_image(path: Path, w: int, h: int) -> CameraInfo:
    """EXIF: make/model/lens, FocalLength, FocalLengthIn35mmFilm, FocalPlaneXResolution."""
    from PIL import ExifTags, Image

    cam = CameraInfo()
    try:
        with Image.open(path) as im:
            exif = im.getexif()
            sub = exif.get_ifd(ExifTags.IFD.Exif)
            B = ExifTags.Base
            cam.make = str(exif.get(B.Make, "") or "").strip("\x00 ")
            cam.model = str(exif.get(B.Model, "") or "").strip("\x00 ")
            cam.lens = str(sub.get(B.LensModel, "") or "").strip("\x00 ")
            cam.lens_focal_mm = _num(sub.get(B.FocalLength))
            cam.equiv_35mm = _num(sub.get(B.FocalLengthIn35mmFilm))
            _from_crop(cam, w, h, "EXIF")
            xres = _num(sub.get(B.FocalPlaneXResolution))
            unit = {2: 25.4, 3: 10.0, 4: 1.0, 5: 0.001}.get(sub.get(B.FocalPlaneResolutionUnit, 2))
            if not cam.sensor_w_mm and xres and unit:
                pitch_mm = unit / xres  # pixel pitch on the sensor
                cam.sensor_w_mm = w * pitch_mm
                cam.sensor_source = f"EXIF focal-plane resolution ({pitch_mm * 1000:.2f} um pixels)"
    except Exception as exc:  # unreadable EXIF: treat as no metadata
        cam.notes.append(f"EXIF unreadable ({type(exc).__name__})")
    return cam


def from_video(path: Path, w: int, h: int) -> CameraInfo:
    """QuickTime / MP4 tags (iPhone and some cameras write make, model, lens, 35 mm focal)."""
    cam = CameraInfo()
    tags = {}
    primaries = transfer = None
    try:
        import av

        with av.open(str(path)) as c:
            tags = {k.lower(): str(v) for k, v in c.metadata.items()}
            for s in c.streams.video[:1]:
                tags.update({k.lower(): str(v) for k, v in s.metadata.items()})
                primaries = getattr(s.codec_context, "color_primaries", None)
                transfer = getattr(s.codec_context, "color_trc", None)
    except Exception:
        pass

    def tag(*names):
        for n in names:
            for k, v in tags.items():
                if k == n or k.endswith("." + n) or k.endswith(":" + n):
                    if v.strip():
                        return v.strip()
        return ""

    cam.make = tag("com.apple.quicktime.make", "make", "manufacturer")
    cam.model = tag("com.apple.quicktime.model", "model", "camera_model")
    cam.lens = tag("com.apple.quicktime.camera.lens_model", "lens_model", "lens")
    cam.equiv_35mm = _num(tag("com.apple.quicktime.camera.focal_length.35mm_equivalent",
                              "focal_length_35mm"))
    cam.lens_focal_mm = _measurement(tag("focal_length", "focallength", "lens_focal_length"))
    if not cam.lens_focal_mm and cam.lens:  # e.g. "iPhone 15 Pro back camera 6.765mm f/1.78"
        m = re.search(r"(\d+(?:\.\d+)?)\s*mm", cam.lens)
        if m:
            cam.lens_focal_mm = _num(m.group(1))
    cam.sensor_w_mm = _measurement(tag("sensor_width_mm", "sensor_width", "filmback_width_mm"))
    if cam.sensor_w_mm:
        cam.sensor_source = "video metadata"
    if w and h:
        _from_crop(cam, w, h, "video metadata")
    cam.colourspace = tag("ocio_colorspace", "input_colorspace", "colorspace", "colourspace")
    cam.colourspace = _arri_colourspace(cam.colourspace) or cam.colourspace
    if not cam.colourspace:
        # FFmpeg enum values from AVColorPrimaries and AVColorTransferCharacteristic.
        cam.colourspace = {
            (1, 1): "Camera Rec.709",
            (1, 13): "sRGB (encoded)",
            (9, 16): "Rec.2100-PQ - Display",
            (9, 18): "Rec.2100-HLG - Display",
        }.get((primaries, transfer), "")
    if path.suffix.lower() == ".mxf" and not w and not h:
        arri = _nuke_clip_metadata(path)
        if arri.codec or arri.name:
            return arri
        cam.notes.extend(arri.notes)
    return cam


def from_exr(header: dict | None, w: int, h: int) -> CameraInfo:
    """OpenEXR 3.2 standard camera attributes, if the camera / converter wrote them."""
    cam = CameraInfo()
    if not header:
        return cam
    get = header.get
    cam.make = str(get("cameraMake", "") or "")
    cam.model = str(get("cameraModel", "") or "")
    cam.lens = str(get("lensModel", "") or "")
    cam.lens_focal_mm = _num(get("effectiveFocalLength")) or _num(get("nominalFocalLength"))
    for key in ("ocio:colorspace", "ocio:ColorSpace", "ocio_colorspace", "inputColorSpace",
                "oiio:ColorSpace", "colorSpace", "colorspace", "colourspace"):
        if isinstance(get(key), str) and get(key).strip():
            cam.colourspace = _arri_colourspace(get(key)) or get(key).strip()
            break
    pitch_um = _num(get("sensorPhotositePitch"))
    rect = get("sensorAcquisitionRectangle")
    if pitch_um:
        width_px = w
        try:  # Box2i: ((xmin, ymin), (xmax, ymax)) in photosites = the image's extent
            (x0, _), (x1, _) = rect
            if x1 > x0:
                width_px = int(x1) - int(x0) + 1
        except Exception:
            pass
        cam.sensor_w_mm = width_px * pitch_um / 1000
        cam.sensor_source = (f"EXR header: {pitch_um:g} um photosites x {width_px} px"
                             + (" (acquisition rectangle)" if width_px != w else ""))
    return cam


def short(lines: list[str]) -> str:
    """One-line summary for the app log, e.g. 'Focal 27.6 mm (Super 35 assumed, 24.89 mm).'"""
    focal = next(x for x in lines if x.startswith("Focal length:")).split()[2]
    back = next(x for x in lines if x.startswith("Filmback:")).split()[1]
    assumed = any("ASSUMED" in x for x in lines)
    return f"Focal {focal} mm on a {back} mm filmback{' (assumed)' if assumed else ''}."


def describe(focal_px: float, w: int, h: int, focal_source: str, cam: CameraInfo) -> list[str]:
    """The camera section of the info txt."""
    hfov = 2 * math.degrees(math.atan(w / (2 * focal_px)))
    vfov = 2 * math.degrees(math.atan(h / (2 * focal_px)))
    equiv = focal_px * FULL_FRAME_DIAG / math.hypot(w, h)
    if cam.sensor_w_mm:
        back_w, back_src = cam.sensor_w_mm, f"from {cam.sensor_source}"
    else:
        back_w = DEFAULT_FILMBACK[1]
        back_src = (f"ASSUMED {DEFAULT_FILMBACK[0]} - no camera / sensor data in the file. "
                    "If you know the camera, use the table below")
    back_h = back_w * h / w
    f_mm = focal_px * back_w / w

    lines = []
    if cam.name or cam.lens:
        lines.append(f"Camera:        {cam.name or '-'}" + (f"   lens: {cam.lens}" if cam.lens else ""))
    lines += [
        f"Focal length:  {f_mm:.{2 if f_mm < 10 else 1}f} mm on the filmback below  ({focal_source})",
        f"Filmback:      {back_w:.2f} x {back_h:.2f} mm (horizontal x vertical aperture,"
        f" {w}x{h} image)",
        f"               {back_src}",
        f"35mm equiv:    {equiv:.1f} mm (full-frame 36 x 24 mm, photo convention, diagonal)",
        f"Field of view: {hfov:.1f} deg horizontal, {vfov:.1f} deg vertical",
    ]
    if cam.lens_focal_mm and cam.sensor_w_mm and "estimated" in focal_source:
        diff = 100 * (f_mm / cam.lens_focal_mm - 1)
        lines.append(f"               Lens metadata says {cam.lens_focal_mm:g} mm: "
                     f"the estimate is {diff:+.0f}%.")
    lines += [
        "  For a 3D camera (Nuke / Maya / 3DEqualizer / Blender), set this focal length",
        "  AND this filmback: any pair with the same ratio gives the same view.",
        "  Same field of view on other filmbacks (horizontal aperture -> focal length):",
    ]
    for name, width in COMMON_FILMBACKS:
        lines.append(f"    {name:30s} {width:6.2f} mm  ->  {focal_px * width / w:6.1f} mm")
    if "estimated" in focal_source:
        lines.append("  The focal length is Depth Pro 2's estimate from the picture, not a lens "
                     "reading.")
    return lines
