"""Command line interface.

  costyle-kit build LOOKS.json [-o OUTDIR]
  costyle-kit inspect FILE.costyle [...]
  costyle-kit xmp PRESET.xmp [...] [-o OUTDIR] [--spec-out DIR] [--experimental]
  costyle-kit fx OP IMAGE [IMAGE ...] [-o OUTDIR] [op options]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import ops
from .costyle import Look, StyleError, read_costyle
from .xmp import convert

FX = ("saturation", "grain", "softlight-pop", "motion-blur", "gradient-map", "texture")


def _floats(s: str) -> list[float]:
    return [float(v) for v in s.split(",")]


def cmd_build(args) -> int:
    data = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    specs = data if isinstance(data, list) else data.get("looks", [data])
    for spec in specs:
        print(Look.from_spec(spec).write(args.out))
    return 0


def cmd_inspect(args) -> int:
    for f in args.files:
        attrs, entries = read_costyle(f)
        print(f"# {f}  ({', '.join(f'{k}={v}' for k, v in attrs.items())})")
        width = max((len(k) for k in entries), default=0)
        for k, v in entries.items():
            print(f"  {k:<{width}}  {v}")
    return 0


def cmd_xmp(args) -> int:
    for f in args.files:
        conv = convert(f, experimental=args.experimental)
        path = Look.from_spec(conv.spec).write(args.out)
        print(path)
        if args.spec_out:
            sp = Path(args.spec_out) / (path.stem + ".json")
            sp.parent.mkdir(parents=True, exist_ok=True)
            sp.write_text(json.dumps(conv.spec, indent=2) + "\n", encoding="utf-8")
        if not args.quiet:
            if conv.mapped:
                print("  mapped:      " + ", ".join(conv.mapped))
            if conv.approximated:
                print("  approximate: " + ", ".join(conv.approximated))
            for k, why in conv.skipped.items():
                print(f"  skipped:     {k} ({why})")
    return 0


def cmd_fx(args) -> int:
    if args.op == "texture" and not args.tex:
        raise SystemExit("fx texture needs --tex PATH")
    out = Path(args.out)
    for src in args.inputs:
        img, is16 = ops.load(src)
        if args.op == "saturation":
            res = ops.saturation(img, args.amount)
        elif args.op == "grain":
            res = ops.add_grain(img, args.amount, args.size, args.roughness, args.seed)
        elif args.op == "softlight-pop":
            res = ops.softlight_pop(img, args.opacity)
        elif args.op == "motion-blur":
            res = ops.motion_blur_region(img, _floats(args.box), args.length)
        elif args.op == "gradient-map":
            res = ops.gradient_map(img, args.dark, args.light, args.opacity)
        else:
            res = ops.texture_blend(img, args.tex, args.mode, args.opacity)
        ext = ".tif" if is16 else ".jpg"
        print(ops.save(res, out / f"{Path(src).stem}_{args.op}{ext}", is16))
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="costyle-kit", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="write .costyle files from a JSON look spec")
    b.add_argument("spec")
    b.add_argument("-o", "--out", default="styles")
    b.set_defaults(func=cmd_build)

    i = sub.add_parser("inspect", help="print the keys of .costyle files")
    i.add_argument("files", nargs="+")
    i.set_defaults(func=cmd_inspect)

    x = sub.add_parser("xmp", help="convert Lightroom/Camera Raw .xmp presets to .costyle")
    x.add_argument("files", nargs="+")
    x.add_argument("-o", "--out", default="styles")
    x.add_argument("--spec-out", help="also write the intermediate JSON spec here, for hand tuning")
    x.add_argument("--experimental", action="store_true",
                   help="write unconfirmed keys (green/blue curves)")
    x.add_argument("-q", "--quiet", action="store_true", help="no conversion report")
    x.set_defaults(func=cmd_xmp)

    f = sub.add_parser("fx", help="apply an image operation to JPG/PNG/TIFF files")
    f.add_argument("op", choices=FX)
    f.add_argument("inputs", nargs="+")
    f.add_argument("-o", "--out", default="fx_out")
    f.add_argument("--amount", type=float, default=50, help="saturation -100..100 / grain 0..100")
    f.add_argument("--size", type=float, default=40, help="grain size 0..100")
    f.add_argument("--roughness", type=float, default=50, help="grain roughness 0..100")
    f.add_argument("--seed", type=int, default=None)
    f.add_argument("--opacity", type=float, default=0.6)
    f.add_argument("--box", default="0.33,0,0.66,1", help="motion-blur area x0,y0,x1,y1 (fractions)")
    f.add_argument("--length", type=float, default=230, help="motion-blur length in px @ 6000 px width")
    f.add_argument("--dark", default="#0a1738")
    f.add_argument("--light", default="#c7ddfa")
    f.add_argument("--tex", help="texture image for 'texture'")
    f.add_argument("--mode", choices=("softlight", "overlay"), default="softlight")
    f.set_defaults(func=cmd_fx)
    return p


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.func(args)
    except StyleError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
