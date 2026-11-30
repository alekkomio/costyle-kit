import json
from pathlib import Path

import pytest

from costyle_kit import Look, StyleError, read_costyle
from costyle_kit.cli import main
from costyle_kit.costyle import color_correction, curve, levels, rgb_multipliers, vignette

EXAMPLE = Path(__file__).parent.parent / "examples" / "looks.example.json"


def test_value_formats():
    assert rgb_multipliers([1, 0.95, 1.05]) == "1;0.95;1.05"
    assert curve([[0, 0], [0.25, 0.2], [1, 1]]) == "0,0;0.25,0.2;1,1"
    assert levels(0.05) == "0;0;0;0.05"
    assert vignette(-0.5) == "-0.5|1|0|1"
    assert color_correction(-10, 6, 0, (255, 0, 0)) == \
        "1,1,1,-10,6,0,255,0,0,-18,18,-100,100,15,0,0,0,0"


@pytest.mark.parametrize("bad", [
    [[0, 0]],                      # too few points
    [[0, 0], [0, 0.5]],            # x not increasing
    [[0, 0], [1.2, 1]],            # out of range
])
def test_curve_rejects(bad):
    with pytest.raises(StyleError):
        curve(bad)


def test_spec_errors():
    with pytest.raises(StyleError):
        Look.from_spec({"contrast": 5})                      # no name
    with pytest.raises(StyleError):
        Look.from_spec({"name": "x", "contrst": 5})          # typo
    with pytest.raises(StyleError):
        Look.from_spec({"name": "x", "grain": {"type": "nope"}})
    with pytest.raises(StyleError):
        Look.from_spec({"name": "x", "raw": {"UUID": "abc"}})
    with pytest.raises(StyleError):
        Look.from_spec({"name": "x", "color_balance": {"master": [1, 0, 1]}})


def test_roundtrip(tmp_path):
    look = Look.from_spec({
        "name": 'A & "B" <test>',
        "contrast": 10,
        "curves": {"rgb": [[0, 0.05], [1, 0.95]], "red": [[0, 0], [1, 1]]},
        "grain": {"type": "harsh", "amount": 60},
        "raw": {"Exposure": "0.3"},
    })
    p = look.write(tmp_path)
    attrs, keys = read_costyle(p)
    assert attrs == {"Engine": "1300"}
    assert keys["Name"] == 'A & "B" <test>'
    assert keys["UUID"] == look.uuid
    assert keys["Contrast"] == "10"
    assert keys["GradationCurve"] == "0,0.05;1,0.95"
    assert keys["FilmGrainType"] == "5"
    assert keys["Exposure"] == "0.3"


def test_uuid_is_stable():
    assert Look("Same").uuid == Look("Same").uuid != Look("Other").uuid


def test_cli_build_and_inspect(tmp_path, capsys):
    assert main(["build", str(EXAMPLE), "-o", str(tmp_path)]) == 0
    files = sorted(tmp_path.glob("*.costyle"))
    assert len(files) == len(json.loads(EXAMPLE.read_text())["looks"])
    assert main(["inspect", str(files[0])]) == 0
    assert "Engine=1300" in capsys.readouterr().out


def test_cli_reports_spec_error(tmp_path, capsys):
    spec = tmp_path / "bad.json"
    spec.write_text(json.dumps({"name": "x", "vignete": 1}))
    assert main(["build", str(spec), "-o", str(tmp_path)]) == 2
    assert "unknown spec keys" in capsys.readouterr().err
