"""XMP conversion tests. All presets here are synthetic and written at runtime."""
import pytest

from costyle_kit import Look, read_costyle
from costyle_kit.cli import main
from costyle_kit.xmp import convert, read_xmp

XMP = """<x:xmpmeta xmlns:x="adobe:ns:meta/">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about=""
    xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/"
    crs:PresetType="Normal"
    crs:Version="16.0"
    crs:ProcessVersion="15.4"
    crs:Contrast2012="+20"
    crs:Saturation="-10"
    crs:Vibrance="+10"
    crs:Clarity2012="+10"
    crs:Shadows2012="+30"
    crs:Blacks2012="-50"
    crs:Exposure2012="+0.30"
    crs:HueAdjustmentOrange="-20"
    crs:SaturationAdjustmentBlue="-40"
    crs:SplitToningShadowHue="200"
    crs:SplitToningShadowSaturation="40"
    crs:SplitToningHighlightHue="40"
    crs:SplitToningHighlightSaturation="20"
    crs:GrainAmount="30"
    crs:GrainSize="25"
    crs:GrainFrequency="50"
    crs:PostCropVignetteAmount="-20"
    crs:IncrementalTemperature="+5">
   <crs:Name>
    <rdf:Alt><rdf:li xml:lang="x-default">Synthetic Test</rdf:li></rdf:Alt>
   </crs:Name>
   <crs:ToneCurvePV2012>
    <rdf:Seq><rdf:li>0, 15</rdf:li><rdf:li>128, 128</rdf:li><rdf:li>255, 245</rdf:li></rdf:Seq>
   </crs:ToneCurvePV2012>
   <crs:ToneCurvePV2012Red>
    <rdf:Seq><rdf:li>0, 0</rdf:li><rdf:li>255, 255</rdf:li></rdf:Seq>
   </crs:ToneCurvePV2012Red>
   <crs:ToneCurvePV2012Blue>
    <rdf:Seq><rdf:li>0, 10</rdf:li><rdf:li>255, 255</rdf:li></rdf:Seq>
   </crs:ToneCurvePV2012Blue>
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>
"""


@pytest.fixture
def preset(tmp_path):
    p = tmp_path / "synthetic.xmp"
    p.write_text(XMP, encoding="utf-8")
    return p


def test_read_xmp(preset):
    scalars, lists, name = read_xmp(preset)
    assert name == "Synthetic Test"
    assert scalars["Contrast2012"] == "+20"
    assert lists["ToneCurvePV2012"] == ["0, 15", "128, 128", "255, 245"]


def test_convert_maps_core_settings(preset):
    c = convert(preset)
    s = c.spec
    assert s["name"] == "Synthetic Test"
    assert s["contrast"] == 10
    assert s["saturation"] == -5          # -10 + vibrance 10 * 0.5
    assert s["shadow_recovery"] == 30
    assert s["levels"]["black"] == pytest.approx(0.04)
    assert s["curves"]["rgb"][0] == [0, round(15 / 255, 4)]
    assert "red" not in s["curves"]       # identity curve dropped
    assert set(s["color_balance"]) == {"shadows", "highlights"}
    assert s["grain"] == {"type": "fine", "amount": 30, "granularity": 25}
    assert s["vignette"] == -0.3
    assert len(s["color_editor"]) == 2


def test_shadow_tint_points_to_hue(preset):
    r, g, b = convert(preset).spec["color_balance"]["shadows"]
    assert b > 1 > r                       # hue 200 = cyan/blue


def test_unmapped_settings_are_reported(preset):
    c = convert(preset)
    assert "Exposure2012" in c.skipped
    assert "IncrementalTemperature" in c.skipped
    assert "ToneCurvePV2012Blue" in c.skipped
    assert "Version" not in c.skipped


def test_experimental_writes_blue_curve(preset):
    c = convert(preset, experimental=True)
    assert "GradationCurveBlue" in c.spec["raw"]


def test_spec_builds_valid_costyle(preset, tmp_path):
    path = Look.from_spec(convert(preset).spec).write(tmp_path / "out")
    _, keys = read_costyle(path)
    assert keys["Name"] == "Synthetic Test"
    assert keys["Contrast"] == "10"
    assert keys["ColorCorrections"].count("1,1,1,") == 2


def test_cli_xmp(preset, tmp_path, capsys):
    out, specs = tmp_path / "styles", tmp_path / "specs"
    assert main(["xmp", str(preset), "-o", str(out), "--spec-out", str(specs)]) == 0
    assert (out / "Synthetic Test.costyle").exists()
    assert (specs / "Synthetic Test.json").exists()
    assert "skipped:" in capsys.readouterr().out
