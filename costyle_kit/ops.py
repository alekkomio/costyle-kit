"""Image operations in numpy, modelled on common Photoshop adjustments.

All functions take and return float32 RGB arrays in 0..1 with shape (H, W, 3).
Pixel-based parameters (blur length, radius, grain size) are given for a
reference width of 6000 px and scale with the actual image width.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter, uniform_filter1d

REFERENCE_WIDTH = 6000


def _scale(a: np.ndarray) -> float:
    return a.shape[1] / REFERENCE_WIDTH


def load(path: str | Path) -> tuple[np.ndarray, bool]:
    """Load JPG/PNG/TIFF as float32 RGB. Returns (array, is_16bit_tiff)."""
    path = Path(path)
    if path.suffix.lower() in (".tif", ".tiff"):
        import tifffile

        a = tifffile.imread(path)
        if a.ndim == 2:
            a = np.stack([a] * 3, axis=-1)
        if a.ndim == 3 and a.shape[0] in (3, 4) and a.shape[-1] not in (3, 4):
            a = np.moveaxis(a, 0, -1)
        a = a[..., :3]
        maxval = 65535.0 if a.dtype == np.uint16 else 255.0
        return a.astype(np.float32) / maxval, a.dtype == np.uint16
    return np.asarray(Image.open(path).convert("RGB"), dtype=np.float32) / 255.0, False


def save(a: np.ndarray, dst: str | Path, sixteen_bit: bool = False) -> Path:
    """Save as 16-bit TIFF (sixteen_bit=True) or as 8-bit JPG/PNG/TIFF by extension."""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    a = np.clip(a, 0, 1)
    if sixteen_bit:
        import tifffile

        dst = dst.with_suffix(".tif")
        tifffile.imwrite(dst, (a * 65535 + 0.5).astype(np.uint16), photometric="rgb")
    else:
        img = Image.fromarray((a * 255 + 0.5).astype(np.uint8))
        if dst.suffix.lower() in (".jpg", ".jpeg"):
            img.save(dst, quality=95)
        else:
            img.save(dst)
    return dst


def luminance(a: np.ndarray) -> np.ndarray:
    return a[..., 0] * 0.299 + a[..., 1] * 0.587 + a[..., 2] * 0.114


def saturation(a: np.ndarray, amount: float) -> np.ndarray:
    """Saturation like Hue/Saturation: -100 (grey) .. +100."""
    lum = luminance(a)[..., None]
    return lum + (a - lum) * (1 + amount / 100)


def softlight(base: np.ndarray, blend: np.ndarray) -> np.ndarray:
    """Photoshop soft light blend mode."""
    d = np.where(base <= 0.25, ((16 * base - 12) * base + 4) * base, np.sqrt(np.clip(base, 0, None)))
    return np.where(
        blend <= 0.5,
        base - (1 - 2 * blend) * base * (1 - base),
        base + (2 * blend - 1) * (d - base),
    )


def overlay(base: np.ndarray, blend: np.ndarray) -> np.ndarray:
    """Photoshop overlay blend mode."""
    return np.where(base <= 0.5, 2 * base * blend, 1 - 2 * (1 - base) * (1 - blend))


def mix(a: np.ndarray, b: np.ndarray, opacity: float) -> np.ndarray:
    return a * (1 - opacity) + b * opacity


def grain(
    shape: tuple[int, int],
    amount: float,
    size: float,
    roughness: float,
    scale: float = 1.0,
    seed: int | None = None,
) -> np.ndarray:
    """Monochrome film grain, zero mean. amount/size/roughness 0..100."""
    rng = np.random.default_rng(seed)
    h, w = shape
    sigma = 0.3 + size / 100 * 2.0 * scale
    coarse = gaussian_filter(rng.standard_normal((h, w)).astype(np.float32), sigma)
    coarse /= coarse.std() + 1e-6
    fine = rng.standard_normal((h, w)).astype(np.float32)
    r = roughness / 100
    n = coarse * (1 - r) + fine * r
    n /= n.std() + 1e-6
    return n * amount / 100 * 0.15


def add_grain(a: np.ndarray, amount=50, size=40, roughness=50, seed=None) -> np.ndarray:
    return a + grain(a.shape[:2], amount, size, roughness, _scale(a), seed)[..., None]


def shadow_lift(a: np.ndarray, shadows: float = 100, radius: float = 30) -> np.ndarray:
    """Shadows/Highlights-style lift of dark regions. shadows 0..100, radius in px @ 6000."""
    lum_blur = gaussian_filter(luminance(a), max(1.0, radius * _scale(a)))
    lift = np.clip(1 - lum_blur / 0.5, 0, 1) ** 2 * 0.45 * (shadows / 100)
    return a + lift[..., None] * (1 - a)


def softlight_pop(a: np.ndarray, opacity: float = 0.6, desaturate: float = -50) -> np.ndarray:
    """Self soft-light: lifted, desaturated copy blended onto the image in soft light."""
    stamp = saturation(shadow_lift(a), desaturate)
    return mix(a, softlight(a, np.clip(stamp, 0, 1)), opacity)


def motion_blur_region(a: np.ndarray, box=(0.33, 0.0, 0.66, 1.0), length: float = 230) -> np.ndarray:
    """Horizontal motion blur inside a rectangle (fractions x0,y0,x1,y1), hard edges."""
    h, w = a.shape[:2]
    x0, y0, x1, y1 = (int(round(v * d)) for v, d in zip(box, (w, h, w, h)))
    if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
        raise ValueError(f"invalid box {box}")
    k = max(3, int(length * _scale(a)))
    left = max(0, x0 - k)
    region = uniform_filter1d(a[:, left:min(w, x1 + k)], size=k, axis=1, mode="nearest")
    out = a.copy()
    out[y0:y1, x0:x1] = region[y0:y1, x0 - left:x0 - left + (x1 - x0)]
    return out


def hex_to_rgb(h: str) -> np.ndarray:
    h = h.lstrip("#")
    if len(h) != 6:
        raise ValueError(f"expected #RRGGBB, got {h!r}")
    return np.array([int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)], dtype=np.float32)


def gradient_map(a: np.ndarray, dark="#0a1738", light="#c7ddfa", opacity: float = 0.5) -> np.ndarray:
    """Two-colour gradient map on luminance, mixed at opacity."""
    lum = np.clip(luminance(a), 0, 1)[..., None]
    d, l = hex_to_rgb(dark), hex_to_rgb(light)
    return mix(a, d + (l - d) * lum, opacity)


def texture_blend(a: np.ndarray, texture_path: str | Path, mode="softlight", opacity=0.6) -> np.ndarray:
    """Blend a greyscale texture over the image; the texture is tiled if smaller."""
    t = Image.open(texture_path).convert("L")
    h, w = a.shape[:2]
    if t.width < w or t.height < h:
        nx, ny = -(-w // t.width), -(-h // t.height)
        big = Image.new("L", (t.width * nx, t.height * ny))
        for i in range(nx):
            for j in range(ny):
                big.paste(t, (i * t.width, j * t.height))
        t = big
    tex = np.asarray(t.crop((0, 0, w, h)), dtype=np.float32)[..., None] / 255.0
    if mode == "overlay":
        res = overlay(a, tex)
    elif mode == "softlight":
        res = softlight(a, tex)
    else:
        raise ValueError("mode must be 'softlight' or 'overlay'")
    return mix(a, res, opacity)
