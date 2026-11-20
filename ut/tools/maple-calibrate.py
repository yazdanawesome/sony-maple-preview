#!/usr/bin/env python3
"""Fit an IMX400 still profile from dark/flat/colour-chart statistics, not photos."""
import argparse
import json

import numpy as np


def calibrate(data):
    width, height = data["size"]
    black = np.asarray(data["black"], dtype=float)
    white = float(data["white"])
    if black.shape != (4,) or not np.isfinite(black).all() or not np.all((0 <= black) & (black < white-16)):
        raise ValueError("black must contain four levels well below the saturation code")
    profile = {"size": [width, height], "black": black.tolist(), "white": white}
    scale = white - black
    if "flat" in data:
        flat = np.asarray(data["flat"], dtype=float) - black[:, None, None]
        if flat.ndim != 3 or flat.shape[0] != 4 or min(flat.shape[1:]) < 3 or np.any(flat < 20):
            raise ValueError("need four black-subtracted flat-field grids above the noise floor")
        v, h = np.array(flat.shape[1:]) // 2
        gain = flat[:, v:v+1, h:h+1] / flat
        if np.any(gain > 4) or np.any(gain < .5):
            raise ValueError("flat-field variation too high: check illumination")
        profile["lsc"] = gain.tolist()
    profile["illuminants"] = []
    errors = []
    for light in data["lights"]:
        raw = (np.asarray(light["patches_raw"], dtype=float) - black) / scale
        target = np.asarray(light["patches_linear_srgb"], dtype=float)
        if raw.ndim != 2 or raw.shape[1] != 4 or not np.isfinite(raw).all():
            raise ValueError("patches_raw must contain four finite CFA levels per patch")
        raw = np.column_stack((raw[:, 0], (raw[:, 1]+raw[:, 2])/2, raw[:, 3]))
        neutrals = np.asarray(light["neutral_indices"], dtype=int)
        test_indices = np.asarray(light["holdout_indices"], dtype=int)
        if (len(raw) < 12 or len(np.unique(neutrals)) < 2 or len(np.unique(test_indices)) < 3 or
                np.any(neutrals < 0) or np.any(neutrals >= len(raw)) or
                np.any(test_indices < 0) or np.any(test_indices >= len(raw)) or
                np.any(raw <= 0) or np.any(raw >= .98) or target.shape != raw.shape or
                not np.isfinite(target).all() or np.any(target < 0) or np.any(target > 1)
                or np.intersect1d(neutrals, test_indices).size):
            raise ValueError("need unclipped chart patches, neutrals, and at least three held-out patches")
        neutral = np.median(raw[neutrals] / raw[neutrals, 1, None], axis=0)
        exposure = np.median(target[neutrals].mean(axis=1)/raw[neutrals, 1])
        camera = raw / neutral * exposure
        test = np.isin(np.arange(len(raw)), test_indices)
        # Enforce M * [1,1,1] = [1,1,1]: solve only against the two chroma axes.
        ab = camera[:, [0, 2]] - camera[:, 1, None]
        coeff, _, rank, _ = np.linalg.lstsq(ab[~test], (target-camera[:, 1, None])[~test], rcond=None)
        if rank != 2:
            raise ValueError("chart lacks enough colour variation")
        matrix = np.stack((coeff[0], 1-coeff.sum(axis=0), coeff[1]), axis=1)
        prediction = camera[test] @ matrix.T
        errors.append(float(np.sqrt(np.mean((prediction-target[test])**2))))
        profile["illuminants"].append({"neutral": neutral.tolist(), "matrix": matrix.tolist()})
    if "noise_pairs" in data:
        profile["noise"] = []
        for fit in sorted(data["noise_pairs"], key=lambda d: d["again"]):
            # Online paired flat difference (A-B) cancels texture/shading;
            # divide its variance by two to estimate a single observation.
            x = (np.asarray(fit["mean_green_codes"]) - np.mean(black[1:3])) / np.mean(scale[1:3])
            y = np.asarray(fit["difference_variances"]) / (2 * np.mean(scale[1:3])**2)
            if len(x) < 3 or len(x) != len(y) or np.ptp(x) < .05 or np.any(y <= 0):
                raise ValueError("need at least three flat pairs over a range of signals")
            a, b = np.polyfit(x, y, 1)
            if a < 0 or b <= 0:
                raise ValueError("bad noise fit; remeasure flats and darks")
            profile["noise"].append({"again": fit["again"], "a": float(a), "b": float(b)})
    return profile, errors


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("statistics", help="JSON; see docs/hw/camera.md")
    p.add_argument("profile", help="output JSON (private if produced from this phone's measurements)")
    args = p.parse_args()
    with open(args.statistics) as f:
        profile, errors = calibrate(json.load(f))
    with open(args.profile, "w") as f:
        json.dump(profile, f, indent=2)
        f.write("\n")
    print("holdout linear RGB RMSE: " + ", ".join(f"{err:.4f}" for err in errors))


if __name__ == "__main__":
    main()
