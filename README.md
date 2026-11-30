# costyle-kit

Convert Lightroom / Camera Raw presets (`.xmp`) to Capture One styles (`.costyle`), build styles from readable JSON, inspect existing styles, and run common Photoshop-style adjustments in numpy, all without opening Capture One, Lightroom or Photoshop.

- **`xmp`** converts `.xmp` presets to `.costyle` and reports every setting it mapped, approximated or skipped.
- **`build`** turns a JSON spec into `.costyle` files. Values are validated, and UUIDs are deterministic, so rebuilding a look gives the same file.
- **`inspect`** prints the raw keys of any `.costyle`.
- **`fx`** applies soft-light pop, film grain, motion blur on a region, gradient map, texture overlay or saturation to JPG/PNG/16-bit TIFF.

Capture One has no open, documented style format. Style keys are usually discovered by saving styles from the UI and diffing the XML. costyle-kit writes down what is known about the format so looks can be versioned, diffed and generated like code.

> Not affiliated with Capture One. The format notes below were worked out by inspection (style engine 1300) and may be incomplete. No styles or presets are shipped in this repository.

## Install

```bash
pip install "git+https://github.com/<user>/costyle-kit#egg=costyle-kit[tiff]"
# or, from a clone
pip install -e ".[dev]"
```

Python 3.10+, numpy, Pillow, SciPy. `tifffile` is only needed for TIFF input and output.

## Lightroom presets → Capture One

```bash
costyle-kit xmp presets/*.xmp -o styles/ --spec-out specs/
```

For every preset you get a `.costyle`, an optional JSON spec for hand tuning (edit it, then `costyle-kit build`), and a report:

```
styles/My Preset.costyle
  mapped:      Saturation, ToneCurvePV2012
  approximate: Contrast2012, Clarity2012, Shadows2012, HSL (2 bands), Grain
  skipped:     Exposure2012 (not mapped)
```

| Lightroom | Capture One | |
|---|---|---|
| Tone curve (RGB, red) | `GradationCurve`, `GradationCurveRed` | exact points |
| Saturation | `Saturation` | 1:1 |
| Contrast, Clarity | `Contrast`, `Clarity` | scaled ×0.5 |
| Vibrance | added to `Saturation` ×0.5 | approximate |
| Shadows (positive) | `ShadowRecovery` | approximate |
| Blacks (negative), Whites (positive) | levels black / white point | approximate |
| Split toning, color grading (hue + saturation) | `ColorBalanceShadow/Midtone/Highlight`, `ColorBalance` | hue → RGB multipliers |
| HSL per band | Color Editor ranges | hue ×0.3, lightness ×0.3, ±22° width |
| Grain amount / size | `FilmGrainAmount` / `Granularity` | roughness ≥ 70 → harsh |
| Post-crop vignette | `Vignetting` | ±100 → ±1.5 EV |
| Temperature / Tint (raw presets) | `WhiteBalanceTemperature/Tint` | absolute Kelvin only |
| Green / blue curves | `GradationCurveGreen/Blue` | only with `--experimental`, key unconfirmed |

Lightroom and Capture One process images differently, so a conversion is a starting point, not a pixel match. All factors are constants at the top of `costyle_kit/xmp.py`. Calibration against real side-by-side renders is the next step, and PRs with measured values are welcome.

Only convert presets you own or are licensed to use, and don't redistribute the converted styles of paid presets.

## Styles from JSON

```bash
costyle-kit build examples/looks.example.json -o styles/
costyle-kit inspect styles/*.costyle
```

Import the files in Capture One via **Styles → Import Styles…**.

### Spec

A file holds one look or `{"looks": [...]}`. Every key except `name` is optional. Unknown keys are rejected, so typos fail loudly.

```jsonc
{
  "name": "My Look",
  "contrast": 10,               // sliders as in the UI
  "saturation": -5,
  "clarity": 4,
  "clarity_method": 3,
  "shadow_recovery": 8,
  "white_balance": {"kelvin": 5200, "tint": 0},
  "color_balance": {            // r;g;b multipliers around 1.0
    "master":     [1, 1, 1],
    "shadows":    [0.92, 1.0, 1.05],
    "midtones":   [1.02, 1.0, 0.98],
    "highlights": [1.04, 1.0, 0.95]
  },
  "curves": {                   // points [x, y] in 0..1, x increasing
    "rgb": [[0, 0.05], [0.5, 0.5], [1, 0.97]],
    "red": [[0, 0], [0.25, 0.2], [1, 1]]
  },
  "levels": {"black": 0.04, "white": 0.98},
  "vignette": -0.5,             // EV; positive brightens the edges
  "grain": {"type": "soft", "amount": 30, "granularity": 40},
  "color_editor": [             // one entry per range
    {"hue": -8, "saturation": 5, "lightness": 0, "rgb": [255, 128, 0], "width": 18, "smoothness": 15}
  ],
  "raw": {"SomeOtherKey": "value"}   // passed through unchanged
}
```

### Format notes (engine 1300)

| Key | Value | Notes |
|---|---|---|
| `ColorBalance`, `ColorBalanceShadow`, `ColorBalanceMidtone`, `ColorBalanceHighlight` | `r;g;b` | multipliers around 1.0 |
| `GradationCurve`, `GradationCurveRed` | `x,y;x,y;…` | points in 0..1 |
| `Shadow` / `Highlight` | `r;g;b;master` | levels input black / white point |
| `Vignetting` | `EV\|1\|0\|1` | positive = brighter edges |
| `FilmGrainType` | `0`–`5` | fine, silver rich, soft, cubic, tabular, harsh |
| `FilmGrainAmount`, `FilmGrainGranularity` | `0`–`100` | |
| `ColorCorrections` | ranges joined by `;` | each `1,1,1,Hue,Sat,Light,R,G,B,-Width,+Width,-100,100,Smoothness,0,0,0,0` |
| `WhiteBalanceTemperature`, `WhiteBalanceTint` | number | Kelvin / tint |

Green and blue channel curves and other keys are not mapped yet. Use `raw` for them, and open an issue or PR once a key is confirmed.

## Image operations

```bash
costyle-kit fx softlight-pop photo.jpg --opacity 0.6
costyle-kit fx grain scan.tif --amount 60 --size 45 --roughness 60 --seed 7
costyle-kit fx motion-blur photo.jpg --box 0.33,0,0.66,1 --length 230
costyle-kit fx gradient-map photo.jpg --dark "#0a1738" --light "#c7ddfa" --opacity 0.5
costyle-kit fx texture photo.jpg --tex paper.jpg --mode overlay --opacity 0.4
costyle-kit fx saturation photo.jpg --amount -40
```

16-bit TIFF in gives 16-bit TIFF out, everything else gives JPG at quality 95. Pixel parameters (blur length, radius, grain size) are given for a 6000 px wide image and scale with the actual width.

Everything is also usable from Python:

```python
from costyle_kit import Look, ops

Look.from_spec({"name": "Test", "contrast": 10}).write("styles/")

img, is16 = ops.load("photo.tif")
img = ops.add_grain(ops.softlight_pop(img, 0.5), amount=40, seed=1)
ops.save(img, "out/photo.tif", sixteen_bit=is16)
```

## Development

```bash
pip install -e ".[dev]"
pytest
```

Tests use synthetic data only: XMP presets are generated at runtime. `.gitignore` blocks style, preset, LUT and image files, so nobody's looks end up in the repo by accident.

## License

MIT
