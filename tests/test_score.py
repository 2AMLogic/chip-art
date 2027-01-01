"""``chip-art score`` against simulated photographs of the four committed swatches."""

import hashlib
import json
import struct
import zlib
from pathlib import Path

import numpy as np
import pytest
import yaml
from PIL import Image, PngImagePlugin, TiffImagePlugin

from gf180_chip_art import optics, photosim, score
from gf180_chip_art.cli import main
from gf180_chip_art.patterns import Grating, Recipe, Solid
from gf180_chip_art.swatch import swatch_grid, swatch_size

BUILD = Path(__file__).resolve().parents[1] / "art" / "swatch" / "build"
CELLS = ("gf180_chip_art__swatch", "sg13g2_swatch", "sg13cmos5l_swatch", "sky130A_swatch")

GF180 = BUILD / "gf180_chip_art__swatch.json"
# Metal1 at 45 degrees, with pitches 0.60 and 1.10 um, respectively.
REFERENCE_TILES = (33, 38)


def shoot(tmp_path, report, shot=None, recipes=None, name="photo.png"):
    sw = score.load_swatch(report)
    shot = shot or photosim.Shot()
    img, corners, card = photosim.render(sw, shot, recipes)
    photosim.save(img, tmp_path / name)
    return tmp_path / name, corners, photosim.capture_for(shot, card)


def by_index(result):
    return {e["index"]: e for e in result["gratings"]}


@pytest.fixture(scope="module")
def matched(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("matched")
    shot = photosim.Shot(blur_px=1.0, noise=0.003, wb_gains=(1.1, 1.0, 0.85), seed=84)
    photo, corners, cap = shoot(tmp, GF180, shot)
    result = score.score(photo, GF180, corners, cap)
    entries = by_index(result)
    low, high = (entries[i] for i in REFERENCE_TILES)
    for tile in (low, high):
        assert tile["usable"] and tile["within_15nm"] is True, tile
    assert high["model_nm"] - low["model_nm"] > 40
    return shot, photo, corners, cap, result


@pytest.mark.parametrize("cell", CELLS)
def test_tiles_are_located_and_identified(cell, tmp_path):
    """Paint the generator's own grid, one colour per recipe, through a
    perspective of the test's own, and read every tile back."""
    report = BUILD / f"{cell}.json"
    rep = json.loads(report.read_text())
    sw = score.load_swatch(report)
    tile_px, gap_px = swatch_size(sw.process, None, rep["pixel_um"])
    grid, key = swatch_grid(sw.process, tile_px=tile_px, gap_px=gap_px)
    assert key == rep["key"] and list(grid.shape) == rep["pixels"]

    colour = {rec: (20 + 2 * i, 250 - 2 * i, 40 + i) for i, (_, rec) in enumerate(sw.recipes)}
    art = np.zeros((*grid.shape, 3), np.uint8)
    for idx, rec in np.ndenumerate(grid):
        if rec is not None:
            art[idx] = colour[rec]
    margin = 2.0 / rep["pixel_um"]  # the CLI's layout margin, in art pixels
    h_px, w_px = grid.shape
    outline = [(-margin, -margin), (w_px + margin, -margin), (w_px + margin, h_px + margin), (-margin, h_px + margin)]
    corners = [(180, 60), (1330, 170), (1210, 1050), (60, 880)]
    to_art = score.homography(corners, outline)
    xx, yy = np.meshgrid(np.arange(1400) + 0.5, np.arange(1100) + 0.5)
    src = np.floor(score.project(to_art, np.stack([xx, yy], axis=-1))).astype(int)
    inside = (src[..., 0] >= 0) & (src[..., 0] < w_px) & (src[..., 1] >= 0) & (src[..., 1] < h_px)
    img = np.zeros((1100, 1400, 3), np.uint8)
    img[inside] = art[src[inside, 1], src[inside, 0]]

    wu, hu = sw.size_um
    h = score.homography([(0, 0), (wu, 0), (wu, hu), (0, hu)], score.check_corners(corners, (1400, 1100)))
    back = score.homography(outline, corners)
    step = tile_px + gap_px
    for i, (_, rec) in enumerate(sw.recipes):
        rows, cols = score.sample_pixels(h, sw.rects_um[i], (1400, 1100))
        assert rows.size >= score.MIN_PIXELS
        assert (img[rows, cols] == colour[rec]).all(), sw.recipes[i][0]
        centre = score.project(back, (gap_px + key[i]["col"] * step + tile_px / 2,
                                      gap_px + key[i]["row"] * step + tile_px / 2))
        assert abs(cols.mean() + 0.5 - centre[0]) < 3 and abs(rows.mean() + 0.5 - centre[1]) < 3

    Image.fromarray(img).save(tmp_path / "p.png")
    cap = photosim.capture_for(photosim.Shot(), (200, 200, 200))
    result = score.score(tmp_path / "p.png", report, corners, cap)
    expected = [i for i, (name, _) in enumerate(sw.recipes) if " grating " in name]
    assert [e["index"] for e in result["gratings"]] == expected
    assert [e["name"] for e in result["gratings"]] == [sw.recipes[i][0] for i in expected]
    assert any("tone" in e["name"] for e in result["gratings"])  # mixed recipes too


@pytest.mark.parametrize("corners", [
    [(0, 0), (100, 0), (100, 100)],
    [(10, 10), (500, 10), (10, 400), (500, 400)],  # crossed
    [(10, 10), (10, 400), (500, 400), (500, 10)],  # mirrored
    [(10, 10), (200, 10), (400, 10), (10, 400)],  # collinear
    [(-5, 10), (500, 10), (500, 400), (10, 400)],  # off the image
    [(float("nan"), 10), (500, 10), (500, 400), (10, 400)],
])
def test_invalid_corners_are_refused(corners, matched):
    with pytest.raises(score.ScoreError, match="corners"):
        score.score(matched[1], GF180, corners, matched[3])


def test_incompatible_keys_are_refused(tmp_path):
    rep = json.loads(GF180.read_text())
    swapped = json.loads(GF180.read_text())
    swapped["key"][0]["name"], swapped["key"][1]["name"] = swapped["key"][1]["name"], swapped["key"][0]["name"]
    for bad in (swapped, {**rep, "process": "sky130A"}, {**rep, "pixels": [300, 366]}):
        path = tmp_path / "bad.json"
        path.write_text(json.dumps(bad))
        with pytest.raises(score.ScoreError, match="incompatible swatch report"):
            score.load_swatch(path)
    with pytest.raises(score.ScoreError, match="incompatible swatch report"):
        score.load_swatch(BUILD.parents[1] / "corner_swatch" / "build" / "gf180_chip_art__corner_swatch.json")


@pytest.mark.parametrize("change, message", [
    ({"white_reference": None}, "missing white_reference"),
    ({"exposure": None}, "missing exposure"),
    ({"exposure": {"simulated_gain": 0}}, "exposure.simulated_gain"),
    ({"exposure": {"time_s": 0.5}}, "exposure.simulated_gain"),
    ({"provenance": "photograph", "exposure": {"time_s": None}}, "exposure.time_s"),
    ({"provenance": "photograph", "exposure": {"simulated_gain": 1}}, "exposure.time_s"),
    ({"provenance": "photograph", "exposure": {"time_s": True}}, "exposure.time_s"),
    ({"provenance": "photograph", "exposure": {"time_s": 0.5, "iso": float("inf")}}, "exposure.iso"),
    ({"provenance": "photograph", "exposure": {"time_s": 0.5, "f_number": -1}}, "exposure.f_number"),
    ({"view": {"mode": "oblique", "elevation": 60, "azimuth": 0, "ring": "false"}}, "view.ring"),
    ({"na": None}, "missing na"),
    ({"illuminant": {"type": "led", "kelvin": 5000}}, "unsupported illuminant"),
    ({"illuminant": {"type": "planckian", "kelvin": 20000}}, "illuminant.kelvin"),
    ({"encoding": "adobe-rgb"}, "unsupported encoding"),
    ({"white_reference": {"rgb": [255, 250, 250]}}, "clipped"),
    ({"white_reference": {"rgb": [10, 10, 10]}}, "too dark"),
])
def test_unsupported_or_missing_calibration_is_refused(change, message, matched):
    with pytest.raises(score.ScoreError, match=message):
        score.score(matched[1], GF180, matched[2], {**matched[3], **change})


def test_ring_capture_can_omit_azimuth():
    cap = photosim.capture_for(photosim.Shot(), (200, 200, 200))
    cap["view"] = {"mode": "oblique", "elevation": 60, "ring": True}
    assert score.parse_capture(cap).view.ring is True
    cap["view"]["ring"] = False
    with pytest.raises(score.ScoreError, match="view.azimuth"):
        score.parse_capture(cap)


def test_grey_input_is_refused(tmp_path, matched):
    Image.new("L", (100, 100)).save(tmp_path / "g.png")
    with pytest.raises(score.ScoreError, match="colour input"):
        score.score(tmp_path / "g.png", GF180, matched[2], matched[3])


def test_native_16_bit_rgb_png_is_refused(tmp_path):
    # Pillow presents this truecolour PNG as RGB and decodes 65280 to 255.
    path = tmp_path / "sixteen.png"
    with path.open("wb") as fp:
        fp.write(b"\x89PNG\r\n\x1a\n")
        PngImagePlugin.putchunk(fp, b"IHDR", struct.pack(">IIBBBBB", 1, 1, 16, 2, 0, 0, 0))
        PngImagePlugin.putchunk(fp, b"IDAT", zlib.compress(struct.pack(">BHHH", 0, 65280, 30000, 0)))
        PngImagePlugin.putchunk(fp, b"IEND")
    with pytest.raises(score.ScoreError, match="8-bit"):
        score.load_photo(path)


def test_native_16_bit_rgb_tiff_is_refused(tmp_path):
    path = tmp_path / "sixteen.tif"
    directory = TiffImagePlugin.ImageFileDirectory_v2()
    # One uncompressed RGB strip, one pixel, three 16-bit samples.
    directory.update({256: 1, 257: 1, 258: (16, 16, 16), 259: 1, 262: 2,
                      273: 0, 277: 3, 278: 1, 279: 6})
    with path.open("wb") as fp:
        directory.save(fp)
        fp.write(struct.pack("<HHH", 65280, 30000, 0))
    with pytest.raises(score.ScoreError, match="8-bit"):
        score.load_photo(path)


@pytest.mark.parametrize("suffix", ["png", "jpg", "tif"])
def test_native_8_bit_photographs_are_accepted(tmp_path, suffix):
    path = tmp_path / f"camera.{suffix}"
    Image.new("RGB", (8, 8), (100, 120, 140)).save(path)
    img, tagged = score.load_photo(path)
    assert img.shape == (8, 8, 3) and img.dtype == np.uint8 and not tagged


def test_matched_fixture_passes(matched):
    result = matched[4]
    assert result["simulated"] and result["provenance"] == "simulated"
    usable = [e for e in result["gratings"] if e["usable"]]
    assert len(usable) >= 20 and all(e["within_15nm"] for e in usable)
    for e in usable:
        assert e["abs_difference_nm"] == abs(e["image_nm"] - e["model_nm"])
    for e in result["gratings"]:
        if not e["usable"]:
            assert e["reasons"] and e["within_15nm"] is None and e["abs_difference_nm"] is None


def test_simulated_tag_overrides_the_stated_provenance(matched):
    cap = {**matched[3], "provenance": "photograph", "exposure": {"time_s": 0.5, "iso": 100, "f_number": 8}}
    result = score.score(matched[1], GF180, matched[2], cap)
    assert result["simulated"] and result["provenance"] == "simulated"


@pytest.mark.parametrize("suffix", ["jpg", "tif", ""])
def test_simulator_refuses_non_png_paths(tmp_path, suffix):
    path = tmp_path / (f"shot.{suffix}" if suffix else "shot")
    with pytest.raises(ValueError, match="PNG"):
        photosim.save(np.zeros((8, 8, 3), dtype=np.uint8), path)
    assert not path.exists()


def test_sweep_counts_errors_just_over_15nm(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(BUILD.parents[2] / "scripts"))
    import score_sweep

    cond = next(c for c in score_sweep.conditions() if c[0] == "noise sigma 0.1")
    run = score_sweep.run_one("sky130A_swatch", 45, cond, tmp_path)
    tile = next(t for t in run["tiles"] if t["index"] == 23)
    assert 15 < tile["error_nm"] < 15.05 and tile["within_15nm"] is False
    counts = score_sweep.summarise([run])
    assert counts["over"] == counts["failed"] > 0


def test_tile_swap_is_a_mismatch(tmp_path, matched):
    shot = matched[0]
    low, high = REFERENCE_TILES
    sw = score.load_swatch(GF180)
    photo, corners, cap = shoot(tmp_path, GF180, shot, {low: sw.recipes[high][1], high: sw.recipes[low][1]})
    got = by_index(score.score(photo, GF180, corners, cap))
    for i in REFERENCE_TILES:
        assert got[i]["usable"] and got[i]["within_15nm"] is False


def test_pitch_change_is_a_mismatch(tmp_path, matched):
    shot = matched[0]
    low = REFERENCE_TILES[0]
    sw = score.load_swatch(GF180)
    (layer, grating), = sw.recipes[low][1].items
    wrong = Recipe.of({layer: Grating(round(grating.pitch_um + 0.2, 3), grating.angle)})
    stack = optics.Stack(sw.process)
    changed = score.Swatch(sw.report, sw.process, [*sw.recipes[:low], ("x", wrong), *sw.recipes[low + 1:]],
                           sw.size_um, sw.rects_um)
    predicted = score.predict(changed, low, shot.view, shot.kelvin, stack)
    assert not predicted["reasons"]
    assert abs(predicted["nm"] - by_index(matched[4])[low]["model_nm"]) > 1.5 * score.LIMIT_NM  # a distinguishable predicted hue
    photo, corners, cap = shoot(tmp_path, GF180, shot, {low: wrong})
    got = by_index(score.score(photo, GF180, corners, cap))[low]
    assert got["usable"] and got["within_15nm"] is False


@pytest.mark.parametrize("shot_kw, reason", [
    ({"width": 120}, "undersampled"),
    ({"exposure": 6.0}, "clipped"),
    ({"exposure": 0.005}, "too_dark"),
])
def test_bad_samples_cannot_pass(shot_kw, reason, tmp_path):
    photo, corners, cap = shoot(tmp_path, GF180, photosim.Shot(**shot_kw))
    got = by_index(score.score(photo, GF180, corners, cap))
    hit = [e for e in got.values() if reason in e["reasons"]]
    assert hit and all(e["within_15nm"] is None and not e["usable"] for e in hit)
    assert any(e["index"] in REFERENCE_TILES for e in hit)


@pytest.mark.parametrize("colour, reason", [
    ((150, 150, 150), "low_purity"),
    ((180, 40, 180), "non_spectral"),
    ((200, 0, 0), "gamut_primary"),
])
def test_chromatically_unsuitable_samples_cannot_pass(colour, reason, tmp_path, matched):
    shot = matched[0]
    img = np.full((1173, 1400, 3), colour, np.uint8)
    Image.fromarray(img).save(tmp_path / "flat.png")
    cap = photosim.capture_for(shot, (200, 200, 200))
    got = score.score(tmp_path / "flat.png", GF180, matched[2], cap)["gratings"]
    assert all(reason in e["reasons"] and e["within_15nm"] is None for e in got)


def test_distinct_count_follows_the_rule(tmp_path, matched):
    photo, corners, cap = matched[1], matched[2], matched[3]
    default = matched[4]["distinct_colours"]
    assert default["provisional"] and default["rule"] == score.DEFAULT_RULE
    coarse = score.score(photo, GF180, corners, cap, {"min_distance": 0.2})["distinct_colours"]
    assert not coarse["provisional"] and 0 < coarse["count"] < default["count"]
    repeated = score.score(photo, GF180, corners, cap, {"min_tiles": 3})["distinct_colours"]
    assert repeated["count"] < default["count"]
    # A known example: three hues, two of them close.
    samples = [(0, np.array([0.60, 0.35])), (1, np.array([0.57, 0.37])), (2, np.array([0.20, 0.60]))]
    assert len(score.count_distinct(samples, score.distinct_rule())) == 2
    assert len(score.count_distinct(samples, score.distinct_rule({"min_distance": 0.01}))) == 3


def test_t6_uses_the_first_matching_colour_in_tile_index_order():
    rule = score.distinct_rule()
    assert rule == {"metric": "uv", "min_distance": 0.04, "min_tiles": 1}
    # The middle xy lies within 0.04 in u'v' of both ends, nearer the right.
    # With the ends first it joins the left group. As first tile it unites all three.
    left, middle, right = (np.array([x, 0.30]) for x in (0.30, 0.35, 0.39))
    assert score.count_distinct([(2, middle), (1, right), (0, left)], rule) == [
        {"first_tile": 0, "tiles": 2}, {"first_tile": 1, "tiles": 1},
    ]
    assert score.count_distinct([(0, middle), (1, left), (2, right)], rule) == [
        {"first_tile": 0, "tiles": 3},
    ]


def test_t6_count_replays_from_the_committed_record(tmp_path, matched):
    """What a measurements/ record holds (the photograph, the capture file, the
    result JSON and the swatch report it names) gives the same count again."""
    photo, cap = matched[1], matched[3]
    (tmp_path / "capture.yaml").write_text(yaml.safe_dump(json.loads(json.dumps(cap))))
    record = json.loads(json.dumps(matched[4]))
    assert record["photograph"]["sha256"] == hashlib.sha256(photo.read_bytes()).hexdigest()
    assert record["swatch"]["report_sha256"] == hashlib.sha256(GF180.read_bytes()).hexdigest()
    assert record["capture"]["encoding"] == cap["encoding"]
    assert record["capture"]["white_reference"] == cap["white_reference"]
    again = score.score(photo, GF180, record["corners_px"],
                        score.load_mapping(tmp_path / "capture.yaml", "capture"))
    assert again["distinct_colours"] == record["distinct_colours"]
    assert record["distinct_colours"]["count"] > 1


def test_t6_regions_come_from_the_swatch_not_the_picture(tmp_path):
    """Six colour bands count as six or as one depending on how the picture is
    cut up, so the cut may only come from the swatch's build report."""
    bands = [(200, 40, 40), (200, 200, 40), (40, 200, 40), (40, 200, 200), (40, 40, 200), (200, 40, 200)]
    img = np.repeat(np.repeat(np.array(bands, np.uint8)[None], 20, axis=1), 120, axis=0)
    flat = score.homography([(0, 0), (120, 0), (120, 120), (0, 120)], [(0, 0), (120, 0), (120, 120), (0, 120)])

    def count(rects):
        samples = []
        for i, rect in enumerate(rects):
            rows, cols = score.sample_pixels(flat, rect, (120, 120))
            samples.append((i, score.chromaticity(score._decode(img[rows, cols], "srgb").mean(axis=0))))
        return len(score.count_distinct(samples, score.DEFAULT_RULE))

    assert count([(x, 0, x + 20, 120) for x in range(0, 120, 20)]) == 6
    assert count([(0, y, 120, y + 20) for y in range(0, 120, 20)]) == 1

    Image.fromarray(img).save(tmp_path / "bands.png")
    art = BUILD.parents[1]
    artworks = [p for p in sorted(art.glob("*/build/*.json")) if p.stem not in CELLS]
    assert art / "owl" / "build" / "gf180_chip_art__owl_140.json" in artworks
    for report in artworks:
        with pytest.raises(score.ScoreError, match="incompatible swatch report"):
            score.score(tmp_path / "bands.png", report, [(0, 0), (120, 0), (120, 120), (0, 120)], {})


def test_t7_leaves_out_only_the_gratings_hidden_under_solid_metal():
    """spec/target-spec.md names tiles 115 to 117 as the only gratings T7 does
    not cover. Every other grating must be one the model can be compared on."""
    sw = score.load_swatch(GF180)
    hidden = []
    for i in sw.gratings():
        layers = sw.recipes[i][1].layers()
        drawn = [layers[name] for name in sw.process.top_down if name in layers]
        grating = next(n for n, pat in enumerate(drawn) if isinstance(pat, Grating))
        if any(isinstance(pat, Solid) for pat in drawn[:grating]):
            hidden.append(i)
    assert hidden == [115, 116, 117]
    assert [sw.recipes[i][0] for i in hidden] == [
        f"M1 grating {pitch} um over field / M3 tone" for pitch in (0.7, 1.0, 1.3)]

    views = [optics.View(mode="oblique", elevation=elevation, azimuth=azimuth, na=0.05)
             for elevation, azimuth in ((45, 45), (45, 0), (75, 90))]
    covered = {i for i in sw.gratings() for view in views
               if not score.predict(sw, i, view, 5600, sw.stack())["reasons"]}
    assert sorted(covered) == [i for i in sw.gratings() if i not in hidden]
    assert len(covered) == 84


def test_wavelength_of_known_colours():
    nm, purity = score.wavelength(score.chromaticity([0, 1, 0]))
    assert 545 < nm < 553 and 0.5 < purity < 1
    assert score.wavelength(score.chromaticity([1, 0, 1]))[0] is None
    assert score.wavelength(score.chromaticity([1, 1, 1]))[1] < 1e-3


def test_command(tmp_path, matched, capsys):
    _, photo, corners, cap, _ = matched
    (tmp_path / "capture.yaml").write_text(json.dumps(cap))
    args = ["score", str(photo), str(GF180), "--capture", str(tmp_path / "capture.yaml"),
            "--corners", *(f"{x},{y}" for x, y in corners)]
    assert main([*args, "-o", str(tmp_path / "r.json"), "--distinct-distance", "0.1"]) == 0
    result = json.loads((tmp_path / "r.json").read_text())
    assert result["simulated"] and result["distinct_colours"]["rule"]["min_distance"] == 0.1
    assert main([*args, "-o", str(tmp_path / "measurements" / "r.json")]) == 2
    assert "simulated" in capsys.readouterr().err
    assert main([*args[:-4], "1,1", "2,2", "3,3", "4,4"]) == 2
    assert "corners" in capsys.readouterr().err
    invalid = tmp_path / "invalid.json"
    assert main([*args, "--distinct-distance", "inf", "-o", str(invalid)]) == 2
    captured = capsys.readouterr()
    assert "min_distance" in captured.err and not captured.out and not invalid.exists()
