"""Read and write Capture One style files (.costyle).

A .costyle is a flat XML list of key/value pairs:

    <?xml version="1.0"?>
    <SL Engine="1300">
        <E K="Name" V="My Look" />
        <E K="Contrast" V="12" />
        ...
    </SL>

This module turns a readable look spec (dict / JSON) into those raw keys,
validates the value formats, and parses existing files back into a dict.
"""
from __future__ import annotations

import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping, Sequence
from xml.sax.saxutils import quoteattr

ENGINE = "1300"
UUID_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/costyle-kit")

GRAIN_TYPES = {
    "fine": 0,
    "silver-rich": 1,
    "soft": 2,
    "cubic": 3,
    "tabular": 4,
    "harsh": 5,
}

# spec key -> costyle key, for plain numeric sliders
SLIDERS = {
    "contrast": "Contrast",
    "saturation": "Saturation",
    "clarity": "Clarity",
    "clarity_method": "ClarityMethod",
    "shadow_recovery": "ShadowRecovery",
}

COLOR_BALANCE_KEYS = {
    "master": "ColorBalance",
    "shadows": "ColorBalanceShadow",
    "midtones": "ColorBalanceMidtone",
    "highlights": "ColorBalanceHighlight",
}

CURVE_KEYS = {
    "rgb": "GradationCurve",
    "red": "GradationCurveRed",
}

HEADER_KEYS = ("StyleSource", "UUID", "Name")


class StyleError(ValueError):
    """Raised when a look spec or a value does not match the .costyle format."""


def _num(v: float) -> str:
    """Compact number formatting: 1.0 -> '1', 0.250 -> '0.25'."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise StyleError(f"expected a number, got {v!r}")
    s = f"{float(v):.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def rgb_multipliers(rgb: Sequence[float]) -> str:
    """Color balance as 'r;g;b' multipliers around 1.0."""
    if len(rgb) != 3:
        raise StyleError(f"color balance needs 3 values, got {rgb!r}")
    for c in rgb:
        if not 0 < float(c) <= 4:
            raise StyleError(f"color balance multiplier out of range (0, 4]: {c!r}")
    return ";".join(_num(c) for c in rgb)


def curve(points: Iterable[Sequence[float]]) -> str:
    """Gradation curve as 'x,y;x,y;...' with 0 <= x, y <= 1 and strictly increasing x."""
    pts = [tuple(p) for p in points]
    if len(pts) < 2:
        raise StyleError("a curve needs at least 2 points")
    last_x = -1.0
    for p in pts:
        if len(p) != 2:
            raise StyleError(f"curve point must be [x, y], got {p!r}")
        x, y = float(p[0]), float(p[1])
        if not (0 <= x <= 1 and 0 <= y <= 1):
            raise StyleError(f"curve point outside 0..1: {p!r}")
        if x <= last_x:
            raise StyleError("curve x values must be strictly increasing")
        last_x = x
    return ";".join(f"{_num(x)},{_num(y)}" for x, y in pts)


def levels(master: float, rgb: Sequence[float] = (0, 0, 0)) -> str:
    """Levels input point as 'r;g;b;master' (used for both Shadow and Highlight)."""
    vals = [*rgb, master]
    if len(vals) != 4:
        raise StyleError("levels rgb needs 3 values")
    for v in vals:
        if not 0 <= float(v) <= 1:
            raise StyleError(f"levels value outside 0..1: {v!r}")
    return ";".join(_num(v) for v in vals)


def vignette(ev: float) -> str:
    """Vignetting amount in EV. Positive brightens the edges, negative darkens them."""
    return f"{_num(ev)}|1|0|1"


def color_correction(
    hue: float,
    saturation: float,
    lightness: float,
    rgb: Sequence[int],
    width: float = 18,
    smoothness: float = 15,
) -> str:
    """One Color Editor range.

    rgb is the centre colour of the range (0..255), width the hue range in
    degrees on each side, smoothness the falloff.
    """
    if len(rgb) != 3 or not all(0 <= int(c) <= 255 for c in rgb):
        raise StyleError(f"color editor rgb must be 3 values 0..255, got {rgb!r}")
    if width <= 0:
        raise StyleError("color editor width must be > 0")
    r, g, b = (int(c) for c in rgb)
    return (
        f"1,1,1,{_num(hue)},{_num(saturation)},{_num(lightness)},"
        f"{r},{g},{b},-{_num(width)},{_num(width)},-100,100,{_num(smoothness)},0,0,0,0"
    )


@dataclass
class Look:
    name: str
    keys: dict[str, str] = field(default_factory=dict)

    @property
    def uuid(self) -> str:
        return str(uuid.uuid5(UUID_NAMESPACE, self.name)).upper()

    @classmethod
    def from_spec(cls, spec: Mapping) -> "Look":
        """Build a look from a readable spec. See README for the full schema."""
        spec = dict(spec)
        name = spec.pop("name", None)
        if not name or not isinstance(name, str):
            raise StyleError("look spec needs a 'name'")
        k: dict[str, str] = {}

        for skey, ckey in SLIDERS.items():
            if skey in spec:
                k[ckey] = _num(spec.pop(skey))

        if "white_balance" in spec:
            wb = spec.pop("white_balance")
            kelvin = wb.get("kelvin")
            if kelvin is None or not 2000 <= kelvin <= 50000:
                raise StyleError("white_balance.kelvin must be between 2000 and 50000")
            k["WhiteBalanceTemperature"] = _num(kelvin)
            k["WhiteBalanceTint"] = _num(wb.get("tint", 0))

        if "color_balance" in spec:
            cb = spec.pop("color_balance")
            unknown = set(cb) - set(COLOR_BALANCE_KEYS)
            if unknown:
                raise StyleError(f"unknown color_balance zones: {sorted(unknown)}")
            for zone, ckey in COLOR_BALANCE_KEYS.items():
                if zone in cb:
                    k[ckey] = rgb_multipliers(cb[zone])

        if "curves" in spec:
            cv = spec.pop("curves")
            unknown = set(cv) - set(CURVE_KEYS)
            if unknown:
                raise StyleError(
                    f"unknown curves {sorted(unknown)} (supported: {sorted(CURVE_KEYS)}; "
                    "use 'raw' for other channels)"
                )
            for ch, ckey in CURVE_KEYS.items():
                if ch in cv:
                    k[ckey] = curve(cv[ch])

        if "levels" in spec:
            lv = spec.pop("levels")
            if "black" in lv:
                k["Shadow"] = levels(lv["black"], lv.get("black_rgb", (0, 0, 0)))
            if "white" in lv:
                k["Highlight"] = levels(lv["white"], lv.get("white_rgb", (1, 1, 1)))

        if "vignette" in spec:
            k["Vignetting"] = vignette(spec.pop("vignette"))

        if "grain" in spec:
            gr = spec.pop("grain")
            gtype = gr.get("type", "fine")
            if gtype not in GRAIN_TYPES:
                raise StyleError(f"grain.type must be one of {sorted(GRAIN_TYPES)}")
            k["FilmGrainType"] = str(GRAIN_TYPES[gtype])
            for gkey, ckey in (("amount", "FilmGrainAmount"), ("granularity", "FilmGrainGranularity")):
                if gkey in gr:
                    v = gr[gkey]
                    if not 0 <= v <= 100:
                        raise StyleError(f"grain.{gkey} must be 0..100")
                    k[ckey] = _num(v)

        if "color_editor" in spec:
            ranges = spec.pop("color_editor")
            k["ColorCorrections"] = ";".join(
                color_correction(
                    r["hue"], r.get("saturation", 0), r.get("lightness", 0), r["rgb"],
                    r.get("width", 18), r.get("smoothness", 15),
                )
                for r in ranges
            )

        if "raw" in spec:
            for rk, rv in spec.pop("raw").items():
                if rk in HEADER_KEYS:
                    raise StyleError(f"raw key {rk!r} is managed by costyle-kit")
                k[str(rk)] = str(rv)

        if spec:
            raise StyleError(f"unknown spec keys: {sorted(spec)}")
        return cls(name=name, keys=k)

    def to_xml(self) -> str:
        lines = [
            '<?xml version="1.0"?>',
            f'<SL Engine="{ENGINE}">',
            '\t<E K="StyleSource" V="Styles" />',
            f'\t<E K="UUID" V="{self.uuid}" />',
            f"\t<E K=\"Name\" V={quoteattr(self.name)} />",
        ]
        for key, val in self.keys.items():
            lines.append(f"\t<E K={quoteattr(key)} V={quoteattr(val)} />")
        lines.append("</SL>")
        return "\n".join(lines) + "\n"

    def write(self, outdir: str | Path) -> Path:
        outdir = Path(outdir)
        outdir.mkdir(parents=True, exist_ok=True)
        safe = "".join(c if c.isalnum() or c in " -_." else "_" for c in self.name).strip()
        path = outdir / f"{safe or 'look'}.costyle"
        path.write_text(self.to_xml(), encoding="utf-8")
        return path


def read_costyle(path: str | Path) -> tuple[dict[str, str], dict[str, str]]:
    """Parse a .costyle. Returns (root attributes, ordered key/value dict)."""
    root = ET.parse(path).getroot()
    if root.tag != "SL":
        raise StyleError(f"not a Capture One style (root <{root.tag}>)")
    entries = {e.get("K"): e.get("V", "") for e in root.iter("E") if e.get("K")}
    return dict(root.attrib), entries
