#!/usr/bin/env python3
"""Deterministic synthetic still ISP tests; no phone images or downloads."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

import numpy as np
from PIL import Image


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TOOLS = Path(__file__).resolve().parent
DEV = Path(os.environ.get("MAPLE_DEVELOP", TOOLS.parent / "maple-develop.py"))
isp = load("isp", DEV)
cal = load("calibration", TOOLS / "maple-calibrate.py")


def pack(raw, padding=0, tail=0):
    h, w = raw.shape
    pixels = raw.reshape(h, w//4, 4)
    out = np.full((h, w*5//4 + padding), 207, np.uint8)
    groups = out[:, :w*5//4].reshape(h, w//4, 5)
    groups[..., :4] = pixels >> 2
    groups[..., 4] = 0
    for i in range(4):
        groups[..., 4] |= ((pixels[..., i] & 3) << (2*i)).astype(np.uint8)
    return out.tobytes() + bytes(tail)


def mosaic(rgb):
    out = np.empty(rgb.shape[1:], np.float32)
    for i, col in enumerate((0, 1, 1, 2)):
        out[i//2::2, i%2::2] = rgb[col, i//2::2, i%2::2]
    return out


def static_scene(h, w):
    y, x = np.indices((h, w), dtype=np.float32)
    y /= h
    x /= w
    # Flat shadow behind five different-frequency strips and isolated corners.
    scene = np.full((h, w), .043, np.float32)
    scene += .2*np.exp(-((x-.77)**2+(y-.13)**2)*1000)
    scene += .23*np.exp(-((x-.81)**2+(y-.60)**2)*500)
    scene += .31*np.exp(-((x-.22)**2+(y-.79)**2)*1000)
    scene += (x < .25)*(y < .28)*(.04+.03*np.sin(144*x)*np.sin(124*y))
    scene += (x > .69)*(y > .72)*(.04+.03*np.sin(196*x)*np.sin(189*y))
    return scene


def series(h, w, shifts=((0, 0), (4, -6), (-6, 4)), seed=421):
    rng = np.random.default_rng(seed)
    bg = static_scene(h, w)
    obs, truths = [], []
    for i, (dy, dx) in enumerate(shifts):
        # Object moves independently; green stays the same at one of its edges.
        rgb = np.repeat(bg[None], 3, axis=0)
        width = w//13
        x = w//3+i*int(w*.095)
        rgb[:, h//2:h//2+h//9, x:x+width] += np.array([.18, .07, .25])[:, None, None]
        raw = mosaic(rgb)
        if int(dy) == dy and int(dx) == dx:
            raw = np.roll(raw, (int(dy), int(dx)), axis=(0, 1))
        else:
            raw = isp.warp(raw, -dy, -dx)
        truths.append(raw)
        obs.append((raw+rng.normal(0, np.sqrt(.00040*raw+.000009), raw.shape)).astype(np.float32))
    return obs, truths


def rmse(x, y):
    return float(np.sqrt(np.mean((x-y)**2)))


def legacy_bilinear(raw):
    out = np.empty((3, *raw.shape), np.float32)
    for col, known in enumerate(([(0, 0)], [(0, 1), (1, 0)], [(1, 1)])):
        values, mask = np.zeros_like(raw), np.zeros_like(raw)
        for y, x in known:
            values[y::2, x::2] = raw[y::2, x::2]
            mask[y::2, x::2] = 1
        kernel = [(0, 0, 4)] + [(y, x, 2) for y, x in isp.CROSS] + [(y, x, 1) for y, x in isp.DIAG]
        out[col] = isp.stencil(values, kernel, pad=1)/isp.stencil(mask, kernel, pad=1)
    return out


class TestStill(unittest.TestCase):
    def test_raw10_strides_truncation_and_phases(self):
        rng = np.random.default_rng(201)
        first, second = rng.integers(0, 1024, (2, 106, 112), dtype=np.uint16)
        with tempfile.TemporaryDirectory() as d:
            f = Path(d)/"frames.raw"
            stride, size = 140+23, (140+23)*106+9
            f.write_bytes(pack(first, 23, 9)+pack(second, 23, 9))
            frames = isp.read_frames(f, 112, 106, stride, size, 2)
            np.testing.assert_array_equal(frames[0], first)
            np.testing.assert_array_equal(frames[1], second)
            np.testing.assert_array_equal(isp.read_frames(f, 112, 106, stride, size, 1)[0], second)
            with f.open("ab") as raw:
                raw.write(b"x")
            with self.assertRaisesRegex(ValueError, "incomplete"):
                isp.read_frames(f, 112, 106, stride, size, 1)

    def test_demosaic_against_bilinear(self):
        y, x = np.indices((256, 312), dtype=np.float32)
        detail = .126*np.cos(.68*x + .13*y) + .085*np.cos(.25*x - .71*y)
        rgb = np.stack((.52+detail, .39+detail, .30+detail))
        raw = mosaic(rgb)
        new = isp.demosaic(raw)
        crop = np.s_[:, 4:-4, 4:-4]
        old_error, new_error = rmse(legacy_bilinear(raw)[crop], rgb[crop]), rmse(new[crop], rgb[crop])
        print(f"\ntexture linear RGB RMSE bilinear={old_error:.5f} MHC={new_error:.5f}")
        self.assertLess(new_error, old_error*.6)
        # Compare a strip at a tile seam with a single untiled window.
        np.testing.assert_array_equal(new[:, 94:99], isp.demosaic(raw[90:104])[:, 4:9])
        flat = np.broadcast_to(np.array([.22, .31, .55], np.float32)[:, None, None], rgb.shape)
        np.testing.assert_allclose(isp.demosaic(mosaic(flat)), flat, atol=1e-6)

    def test_aligned_motion_and_shadows(self):
        h, w = 288, 384
        frames, truth = series(h, w)
        out, anchor, accepted, coverage = isp.merge_burst(frames, (.00040, .000009))
        self.assertEqual(accepted, 2)
        self.assertGreater(coverage, .7)
        flat = np.s_[54:116, 95:181]
        motion = np.s_[h//2+1:h//2+h//9-1, w//3-8:w*2//3]
        median = np.median(frames, axis=0)
        base = rmse(frames[anchor][flat], truth[anchor][flat])
        merged = rmse(out[flat], truth[anchor][flat])
        ghost_old, ghost_new = rmse(median[motion], truth[anchor][motion]), rmse(out[motion], truth[anchor][motion])
        print(f"\nshadow RAW RMSE single={base:.5f} merged={merged:.5f}; "
              f"moving ROI RMSE unaligned median={ghost_old:.5f} robust={ghost_new:.5f}")
        self.assertLess(merged, base*.76)
        self.assertLess(ghost_new, ghost_old*.25)

    def test_subpixel_and_unrelated_scene(self):
        scene = static_scene(192, 254)
        dy, dx = 2.25, -3.43
        src = isp.warp(scene, -dy, -dx)
        np.testing.assert_allclose(isp.registration(scene, src), (dy, dx), atol=.09)
        self.assertIsNone(isp.registration(scene, scene[::-1, ::-1]))
        constant = [np.full((96, 96), x, np.float32) for x in (.096, .09, .099)]
        out, a, n, coverage = isp.merge_burst(constant, (.0004, .000009))
        self.assertEqual((n, coverage), (0, 0))
        np.testing.assert_array_equal(out, constant[a])

    def test_exposure_bracket_shadows_motion_and_clipping(self):
        h, w = 288, 384
        rng = np.random.default_rng(400)
        ratio, (a, b) = 3.6, (.00040, .000009)
        bg = static_scene(h, w)
        clean = bg.copy()
        clean[32:70, 198:236] = .61  # bright lamp that clips long, but not short
        moved = clean.copy()
        clean[138:165, 145:178] += .12
        moved[138:165, 194:227] += .12
        short = (clean+rng.normal(0, np.sqrt(a*clean+b), clean.shape)).astype(np.float32)
        moving = moved*ratio
        long = np.clip(moving+rng.normal(0, np.sqrt(a*moving+b), moving.shape), 0, 1).astype(np.float32)
        long = np.roll(long, (4, -6), axis=(0, 1))
        out, status, coverage = isp.merge_long_exposure(short, long, ratio, (a, b))
        self.assertEqual(status, "blended")
        self.assertGreater(coverage, .6)
        flat = np.s_[54:116, 95:181]
        moving_only = np.s_[146:157, 148:174]
        clipped = np.s_[40:62, 206:226]
        np.testing.assert_array_equal(out[clipped], short[clipped])
        np.testing.assert_array_equal(out[moving_only], short[moving_only])
        base = rmse(short[flat], clean[flat])
        after = rmse(out[flat], clean[flat])
        print(f"\nbracket shadow RMSE short={base:.5f} blended={after:.5f}; "
              "moving and clipped areas exactly match the short frame")
        self.assertLess(after, base*.70)

    def test_bracket_fallback_at_or_below_noise_floor(self):
        flat = np.full((192, 256), .0015, np.float32)
        rb = (.0004, .000009)
        out, mode, _ = isp.merge_long_exposure(flat, 2*flat, 3., rb)
        self.assertEqual(mode, "short")
        np.testing.assert_array_equal(out, flat)
        visible = (static_scene(*flat.shape) * .16).astype(np.float32)
        out, mode, _ = isp.merge_long_exposure(flat, visible, 3., rb)
        self.assertEqual(mode, "long-only")
        np.testing.assert_array_equal(out, visible)
        out, mode, _ = isp.merge_long_exposure(flat, visible, 7.33, rb)
        self.assertEqual(mode, "long-only")
        np.testing.assert_array_equal(out, visible)
        with self.assertRaisesRegex(ValueError, "invalid exposure bracket"):
            isp.merge_long_exposure(flat, visible, 8.1, rb)

    def test_hot_pixel_highlight_and_exif(self):
        w, h = 320, 220
        neutral = np.repeat(np.linspace(.03, .11, w, dtype=np.float32)[None], h, axis=0)
        neutral[20:80, 32:96] = .50
        neutral[20:80, 128:192] = .72
        neutral[30:56, 230:254] = .94
        neutral[122, 82] = .92
        clipped = isp.clipping(neutral)
        noise = (.00035, .00001)
        isp.correct_raw(neutral, isp.FALLBACK, noise)
        self.assertLess(neutral[122, 82], .06)
        old_gain = np.clip(.92/np.quantile(neutral, .99), 1., 24.)
        pixels, _ = isp.render(neutral, isp.FALLBACK, noise, sensor_clipped=clipped)
        whites = [float(np.mean(pixels[37:48, i:i+12])) for i in (48, 144, 235)]
        print(f"\nhighlight patch JPEG codes {whites}; legacy hard clip gain={old_gain:.2f}")
        self.assertGreater(whites[2]-whites[1], 3)
        self.assertLess(whites[2], 254)
        self.assertGreater(.94*old_gain, 1)
        with tempfile.TemporaryDirectory() as d:
            before, after = Path(d)/"before.jpg", Path(d)/"after.jpg"
            old = Image.Exif()
            old[274], old[272], old[256] = 8, "Test", 28
            old[34665] = {36867: "2026:01:01 00:00:00", 40962: 28}
            Image.new("RGB", (28, 24)).save(before, exif=old)
            isp.write_jpeg(after, pixels, before)
            with Image.open(after) as im:
                self.assertEqual(im.size, (w, h))
                self.assertIn("icc_profile", im.info)
                self.assertEqual(im.getexif()[274], 8)
                self.assertEqual(im.getexif().get_ifd(34665)[40962], w)
                self.assertEqual(im.getexif().get_ifd(34665)[36867], "2026:01:01 00:00:00")
                im.load()

    def test_two_illuminant_calibration_with_holdout(self):
        rng = np.random.default_rng(15)
        black = np.array([63, 64, 65, 66])
        camera = rng.uniform(.14, .60, (24, 3))
        camera[:4] = np.array([.14, .27, .42, .58])[:, None]
        lights = []
        for neutral, ccm in (([.85, 1, 1.11], [[1.17, -.12, -.05], [-.11, 1.21, -.10], [-.04, -.16, 1.20]]),
                             ([1.23, 1, .68], [[1.23, -.20, -.03], [-.12, 1.25, -.13], [-.08, -.15, 1.23]])):
            light = (camera*np.array(neutral))[:, [0, 1, 1, 2]]
            patches = np.round(black+light*(1023-black)+rng.normal(0, .22, light.shape))
            lights.append({"patches_raw": patches.tolist(),
                           "patches_linear_srgb": (camera@np.array(ccm).T).tolist(),
                           "neutral_indices": [0, 1, 2, 3], "holdout_indices": [8, 14, 21]})
        flat = (black[:, None, None]+130*np.broadcast_to(
            [[.67, .78, .68], [.80, 1, .86], [.68, .82, .65]], (4, 3, 3))).tolist()
        fit = {"again": 10, "mean_green_codes": [95., 200., 500.]}
        signal = (np.array(fit["mean_green_codes"])-64.5)/(1023-64.5)
        fit["difference_variances"] = (2*(1023-64.5)**2*(.0004*signal+.000009)).tolist()
        p, err = cal.calibrate({"size": [320, 220], "black": black.tolist(), "white": 1023,
                                "lights": lights, "flat": flat, "noise_pairs": [fit]})
        holdout = lights[0]["holdout_indices"]
        generic = camera[holdout] @ np.asarray(isp.FALLBACK["illuminants"][0]["matrix"]).T
        baseline = rmse(generic, np.asarray(lights[0]["patches_linear_srgb"])[holdout])
        print(f"\nsynthetic held-out colour chart linear RGB RMSE generic={baseline:.5f} "
              f"fit={err[0]:.5f}/{err[1]:.5f}")
        self.assertLess(max(err), min(baseline*.1, .002))
        np.testing.assert_allclose(p["noise"][0]["a"], .0004)
        np.testing.assert_allclose(p["noise"][0]["b"], .000009)
        with tempfile.TemporaryDirectory() as d:
            f = Path(d)/"profile.json"
            f.write_text(json.dumps(p))
            self.assertEqual(isp.profile_load(f, 320, 220), p)
            with self.assertRaisesRegex(ValueError, "sensor mode"):
                isp.profile_load(f, 640, 440)
        for light in p["illuminants"]:
            # The run-time AWB should recover metered neutrals under both lights.
            flat = np.broadcast_to((.16*np.array(light["neutral"], np.float32))[:, None, None], (3, 220, 320))
            wb, mat = isp.illuminant(mosaic(flat), p)
            np.testing.assert_allclose(wb*np.array(light["neutral"]), 1, atol=.016)
            np.testing.assert_allclose(mat, light["matrix"], atol=.016)

    def test_calibration_statistics_only(self):
        frame = np.zeros((120, 160), np.uint16)
        for i, value in enumerate((64, 65, 66, 68)):
            frame[i//2::2, i%2::2] = value
        frames = [frame, frame]
        self.assertEqual(isp.measure(frames, {"kind": "dark"})["p50"], [64, 65, 66, 68])
        self.assertEqual(isp.measure(frames, {"kind": "chart", "patches": [[16, 18, 20, 22]]}),
                         {"patches_raw": [[64, 65, 66, 68]]})
        flat = np.asarray(isp.measure([frame+160], {"kind": "flat", "grid": [3, 3]})["flat"])
        np.testing.assert_array_equal(flat[:, 0, 0], [224, 225, 226, 228])
        noise = isp.measure([frame, frame+1], {"kind": "noise", "roi": [16, 18, 40, 62]})
        self.assertEqual(noise, {"mean_green_code": 66., "difference_variance": 0.})
        with self.assertRaisesRegex(ValueError, "even-aligned"):
            isp.measure(frames, {"kind": "chart", "patches": [[17, 18, 20, 22]]})


def fixture(path):
    frames, _ = series(1896, 2528)
    with open(path, "wb") as stream:
        for raw in frames:
            stream.write(pack(np.clip(np.rint(raw*959+64), 0, 1023).astype(np.uint16)))


def benchmark(repeats, baseline=None):
    w, h = 2528, 1896
    with tempfile.TemporaryDirectory() as d:
        f, output = Path(d)/"synth.raw", Path(d)/"test.jpg"
        # Keep the generator's memory high-water mark out of child ISP timings.
        subprocess.run([sys.executable, "-B", __file__, "--fixture", str(f)], check=True)
        modes = [("single", DEV), ("night", DEV)]
        if baseline:
            modes.append(("legacy", baseline))
        for mode, script in modes:
            samples = []
            for _ in range(repeats):
                args = [sys.executable, "-B", str(script), str(f), str(output)]
                if mode != "legacy":
                    args += ["--mode", mode]
                start = time.monotonic()
                subprocess.run(args, check=True)
                samples.append(time.monotonic()-start)
                with Image.open(output) as jpeg:
                    jpeg.verify()
                    assert jpeg.size == (w, h)
            print(f"4.8 MP {mode}: n={len(samples)} median={np.median(samples):.2f}s "
                  f"p95={np.quantile(samples, .95):.2f}s", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", type=int, default=0, metavar="REPEATS")
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--fixture", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.fixture:
        fixture(args.fixture)
        sys.exit(0)
    result = unittest.main(argv=[sys.argv[0]], exit=False)
    if not result.result.wasSuccessful():
        sys.exit(1)
    if args.benchmark:
        benchmark(args.benchmark, args.baseline)
