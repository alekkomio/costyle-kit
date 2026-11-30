"""Convert Lightroom / Camera Raw presets (.xmp) to costyle-kit look specs.

Lightroom and Capture One use different processing engines, so this is an
approximation, not a pixel match. Every mapping lives in the tables below so
it can be tuned once compared against real conversions. Settings without a
known Capture One counterpart are reported, never silently dropped.
"""
from __future__ import annotations

import colorsys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

CRS = "http://ns.adobe.com/camera-raw-settings/1.0/"
RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"

# Lightroom slider -> (spec key, factor). Unverified scale factors, tune here.
SLIDER_MAP = {
    "Contrast2012": ("contrast", 0.5),
    "Saturation": ("saturation", 1.0),
    "Clarity2012": ("clarity", 0.5),
}

# Lightroom HSL band -> centre colour in Capture One's Color Editor
HSL_BANDS = {
    "Red": (255, 0, 0),
    "Orange": (255, 128, 0),
    "Yellow": (255, 255, 0),
    "Green": (0, 255, 0),
    "Aqua": (0, 255, 255),
    "Blue": (0, 0, 255),
    "Purple": (128, 0, 255),
    "Magenta": (255, 0, 255),
}
HSL_HUE_FACTOR = 0.3      # LR hue -100..100 -> degrees
HSL_SAT_FACTOR = 1.0
HSL_LUM_FACTOR = 0.3
HSL_WIDTH = 22            # degrees each side, bands are ~45 degrees apart

COLOR_GRADE_STRENGTH = 0.25   # saturation 100 -> +-25 % channel multiplier
VIGNETTE_EV_PER_100 = 1.5
LEVELS_PER_100 = 0.08         # Blacks -100 -> black point 0.08

# Keys that describe the preset itself, not the image
META_KEYS = {
    "PresetType", "Cluster", "UUID", "SupportsAmount", "SupportsAmount2", "SupportsColor",
    "SupportsMonochrome", "SupportsHighDynamicRange", "SupportsNormalDynamicRange",
    "SupportsSceneReferred", "SupportsOutputReferred", "CameraModelRestriction", "Copyright",
    "ContactInfo", "Version", "ProcessVersion", "HasSettings", "Name", "ShortName",
    "SortName", "Group", "Description", "RequiresRGBTables", "ToneCurveName2012",
    "AlreadyApplied", "CompatibleVersion", "PresetGroup",
}


@dataclass
class Conversion:
    spec: dict
    mapped: list[str] = field(default_factory=list)
    approximated: list[str] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)   # key -> reason


def read_xmp(path: str | Path) -> tuple[dict[str, str], dict[str, list[str]], str | None]:
    """Return (scalar crs settings, list-valued crs settings, preset name)."""
    root = ET.parse(path).getroot()
    scalars: dict[str, str] = {}
    lists: dict[str, list[str]] = {}
    name = None
    for desc in root.iter(f"{{{RDF}}}Description"):
        for k, v in desc.attrib.items():
            if k.startswith(f"{{{CRS}}}"):
                scalars[k[len(CRS) + 2:]] = v
        for child in desc:
            if not child.tag.startswith(f"{{{CRS}}}"):
                continue
            key = child.tag[len(CRS) + 2:]
            items = [li.text or "" for li in child.iter(f"{{{RDF}}}li")]
            if key == "Name":
                name = items[0] if items else (child.text or "").strip() or None
            elif items:
                lists[key] = items
            elif child.text and child.text.strip():
                scalars[key] = child.text.strip()
    if name is None and scalars.get("Name"):
        name = scalars["Name"]
    return scalars, lists, name


def _f(scalars: dict, key: str, default: float = 0.0) -> float:
    try:
        return float(scalars.get(key, default))
    except ValueError:
        return default


def _tint(hue: float, sat: float) -> list[float]:
    """Hue (deg) + saturation (0..100) -> r;g;b multipliers around 1.0."""
    rgb = colorsys.hsv_to_rgb((hue % 360) / 360, 1, 1)
    mean = sum(rgb) / 3
    s = sat / 100 * COLOR_GRADE_STRENGTH
    return [round(1 + (c - mean) * s, 4) for c in rgb]


def _curve(points: list[str]) -> list[list[float]] | None:
    pts = []
    for p in points:
        x, y = (float(v) for v in p.split(","))
        pts.append([round(x / 255, 4), round(y / 255, 4)])
    pts.sort()
    if len(pts) < 2 or all(abs(x - y) < 1e-4 for x, y in pts):
        return None  # identity curve
    return pts


def convert(path: str | Path, name: str | None = None, experimental: bool = False) -> Conversion:
    """Convert one .xmp preset into a look spec."""
    scalars, lists, xmp_name = read_xmp(path)
    spec: dict = {"name": name or xmp_name or Path(path).stem}
    c = Conversion(spec)
    used: set[str] = set()

    def take(*keys):
        used.update(keys)

    # sliders
    for lr, (sk, factor) in SLIDER_MAP.items():
        if lr in scalars:
            take(lr)
            v = _f(scalars, lr)
            if v:
                spec[sk] = round(v * factor, 2)
                (c.mapped if factor == 1 else c.approximated).append(lr)

    vib = _f(scalars, "Vibrance")
    take("Vibrance")
    if vib:
        spec["saturation"] = round(spec.get("saturation", 0) + vib * 0.5, 2)
        c.approximated.append("Vibrance (folded into saturation)")

    shadows = _f(scalars, "Shadows2012")
    take("Shadows2012")
    if shadows > 0:
        spec["shadow_recovery"] = round(shadows, 2)
        c.approximated.append("Shadows2012")
    elif shadows < 0:
        c.skipped["Shadows2012"] = "negative shadows have no direct counterpart"

    # levels from blacks / whites
    levels = {}
    blacks, whites = _f(scalars, "Blacks2012"), _f(scalars, "Whites2012")
    take("Blacks2012", "Whites2012")
    if blacks < 0:
        levels["black"] = round(-blacks / 100 * LEVELS_PER_100, 4)
        c.approximated.append("Blacks2012")
    elif blacks > 0:
        c.skipped["Blacks2012"] = "raised blacks: use a lifted curve start instead"
    if whites > 0:
        levels["white"] = round(1 - whites / 100 * LEVELS_PER_100, 4)
        c.approximated.append("Whites2012")
    elif whites < 0:
        c.skipped["Whites2012"] = "lowered whites: use a curve end below 1 instead"
    if levels:
        spec["levels"] = levels

    # white balance (only absolute values from raw presets)
    take("WhiteBalance", "Temperature", "Tint", "IncrementalTemperature", "IncrementalTint")
    if "Temperature" in scalars and scalars.get("WhiteBalance", "Custom") == "Custom":
        spec["white_balance"] = {"kelvin": _f(scalars, "Temperature"), "tint": _f(scalars, "Tint")}
        c.mapped.append("Temperature/Tint")
    for inc in ("IncrementalTemperature", "IncrementalTint"):
        if _f(scalars, inc):
            c.skipped[inc] = "relative white balance (JPEG presets) has no style key"

    # tone curves
    curves = {}
    for lr, ch in (("ToneCurvePV2012", "rgb"), ("ToneCurvePV2012Red", "red")):
        if lr in lists:
            take(lr)
            pts = _curve(lists[lr])
            if pts:
                curves[ch] = pts
                c.mapped.append(lr)
    for lr, ck in (("ToneCurvePV2012Green", "GradationCurveGreen"),
                   ("ToneCurvePV2012Blue", "GradationCurveBlue")):
        if lr in lists:
            take(lr)
            pts = _curve(lists[lr])
            if not pts:
                continue
            if experimental:
                spec.setdefault("raw", {})[ck] = ";".join(f"{x:g},{y:g}" for x, y in pts)
                c.approximated.append(f"{lr} (experimental key {ck})")
            else:
                c.skipped[lr] = f"C1 key unconfirmed, use --experimental to write {ck}"
    if curves:
        spec["curves"] = curves

    # color balance from split toning / color grading
    cb = {}
    for zone, lr in (("shadows", "SplitToningShadow"), ("highlights", "SplitToningHighlight"),
                     ("midtones", "ColorGradeMidtone"), ("master", "ColorGradeGlobal")):
        hk, sk = f"{lr}Hue", f"{lr}Saturation" if lr.startswith("Split") else f"{lr}Sat"
        take(hk, sk)
        if _f(scalars, sk):
            cb[zone] = _tint(_f(scalars, hk), _f(scalars, sk))
            c.approximated.append(f"{lr} hue/saturation")
    if cb:
        spec["color_balance"] = cb
    for k in ("SplitToningBalance", "ColorGradeBlending", "ColorGradeShadowLum",
              "ColorGradeHighlightLum", "ColorGradeMidtoneLum", "ColorGradeGlobalLum"):
        take(k)
        if k in scalars and _f(scalars, k) not in (0.0, 50.0 if k == "ColorGradeBlending" else 0.0):
            c.skipped[k] = "no color balance equivalent"

    # HSL -> color editor
    ranges = []
    for band, rgb in HSL_BANDS.items():
        h = _f(scalars, f"HueAdjustment{band}")
        s = _f(scalars, f"SaturationAdjustment{band}")
        l = _f(scalars, f"LuminanceAdjustment{band}")
        take(f"HueAdjustment{band}", f"SaturationAdjustment{band}", f"LuminanceAdjustment{band}")
        if h or s or l:
            ranges.append({
                "hue": round(h * HSL_HUE_FACTOR, 2),
                "saturation": round(s * HSL_SAT_FACTOR, 2),
                "lightness": round(l * HSL_LUM_FACTOR, 2),
                "rgb": list(rgb),
                "width": HSL_WIDTH,
            })
    if ranges:
        spec["color_editor"] = ranges
        c.approximated.append(f"HSL ({len(ranges)} bands)")

    # grain
    take("GrainAmount", "GrainSize", "GrainFrequency")
    amount = _f(scalars, "GrainAmount")
    if amount:
        spec["grain"] = {
            "type": "harsh" if _f(scalars, "GrainFrequency", 50) >= 70 else "fine",
            "amount": min(100, round(amount, 2)),
            "granularity": min(100, round(_f(scalars, "GrainSize", 25), 2)),
        }
        c.approximated.append("Grain")

    # vignette
    take("PostCropVignetteAmount")
    vig = _f(scalars, "PostCropVignetteAmount")
    if vig:
        spec["vignette"] = round(vig / 100 * VIGNETTE_EV_PER_100, 3)
        c.approximated.append("PostCropVignetteAmount")

    # report everything else with a non-default value
    for k, v in {**scalars, **{k: "list" for k in lists}}.items():
        if k in used or k in META_KEYS or k in c.skipped:
            continue
        if v in ("0", "+0", "0.0", "", "False", "false", "list") and k not in lists:
            continue
        c.skipped[k] = "not mapped"
    return c
