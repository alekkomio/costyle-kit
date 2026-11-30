import numpy as np
import pytest
from PIL import Image

from costyle_kit import ops
from costyle_kit.cli import main


@pytest.fixture
def img():
    rng = np.random.default_rng(0)
    return rng.random((60, 90, 3)).astype(np.float32)


def test_softlight_neutral_blend_is_identity(img):
    assert np.allclose(ops.softlight(img, np.full_like(img, 0.5)), img)


def test_overlay_neutral_blend_is_identity(img):
    assert np.allclose(ops.overlay(img, np.full_like(img, 0.5)), img, atol=1e-6)


def test_saturation_extremes(img):
    grey = ops.saturation(img, -100)
    assert np.allclose(grey[..., 0], grey[..., 1]) and np.allclose(grey[..., 1], grey[..., 2])
    assert np.allclose(ops.saturation(img, 0), img, atol=1e-6)


def test_grain_is_zero_mean_and_seeded():
    g1 = ops.grain((200, 200), 50, 40, 50, seed=1)
    g2 = ops.grain((200, 200), 50, 40, 50, seed=1)
    assert np.array_equal(g1, g2)
    assert abs(g1.mean()) < 0.01
    assert np.allclose(ops.grain((50, 50), 0, 40, 50, seed=1), 0)


def test_motion_blur_only_inside_box(img):
    out = ops.motion_blur_region(img, (0.5, 0.0, 1.0, 1.0), length=6000)
    assert np.array_equal(out[:, :45], img[:, :45])
    assert not np.array_equal(out[:, 45:], img[:, 45:])
    with pytest.raises(ValueError):
        ops.motion_blur_region(img, (0.6, 0, 0.4, 1))


def test_gradient_map_and_pop_stay_in_range(img):
    for res in (ops.gradient_map(img), ops.softlight_pop(img), ops.shadow_lift(img)):
        assert res.shape == img.shape
        assert res.min() >= -1e-6 and res.max() <= 1 + 1e-6


def test_texture_tiles_small_texture(img, tmp_path):
    tex = tmp_path / "tex.png"
    Image.fromarray(np.full((10, 10), 128, np.uint8)).save(tex)
    out = ops.texture_blend(img, tex, "softlight", 1.0)
    assert out.shape == img.shape
    assert np.allclose(out, img, atol=0.01)  # mid-grey texture ~ no change


def test_16bit_tiff_roundtrip(img, tmp_path):
    pytest.importorskip("tifffile")
    p = ops.save(img, tmp_path / "a.tif", sixteen_bit=True)
    back, is16 = ops.load(p)
    assert is16 and np.allclose(back, img, atol=1 / 65535)


def test_cli_fx(img, tmp_path):
    src = tmp_path / "in.png"
    ops.save(img, src)
    assert main(["fx", "grain", str(src), "-o", str(tmp_path / "out"), "--seed", "3"]) == 0
    assert (tmp_path / "out" / "in_grain.jpg").exists()
