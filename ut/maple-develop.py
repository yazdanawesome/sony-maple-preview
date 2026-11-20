#!/usr/bin/python3
"""Offline IMX400 still ISP. Packed RGGB10 in, sRGB JPEG out; CPU only."""
import argparse
import json
import math
import os
import resource
import sys
import time

import numpy as np
from PIL import Image


DEFAULT_PROFILE = "/etc/maple/imx400-still.json"
FALLBACK = {
    "size": [2528, 1896],
    "black": [64] * 4,
    "white": 1023,
    # Conservative existing colour transform, NOT a measured module profile.
    "illuminants": [{"neutral": [1, 1, 1],
                     "matrix": [[1.55, -.40, -.15], [-.25, 1.45, -.20], [-.05, -.45, 1.50]]}],
}
WEIGHTS = (.2126, .7152, .0722)


def profile_load(path, width, height):
    with open(path) as stream:
        p = json.load(stream)
    if p.get("size") != [width, height]:
        raise ValueError("profile does not match sensor mode")
    black, white = np.asarray(p["black"]), float(p["white"])
    if (black.shape != (4,) or not np.isfinite(black).all()
            or not 0 < white <= 1023 or np.any(black < 0) or np.any(black >= white - 16)):
        raise ValueError("invalid black/white levels")
    if "lsc" in p:
        grid = np.asarray(p["lsc"])
        if (grid.ndim != 3 or grid.shape[0] != 4 or min(grid.shape[1:]) < 2
                or max(grid.shape[1:]) > 64 or not np.isfinite(grid).all()
                or np.any(grid < .5) or np.any(grid > 4)):
            raise ValueError("invalid lens shading grid")
    lights = p["illuminants"]
    if not 1 <= len(lights) <= 2:
        raise ValueError("one or two illuminants required")
    neutrals = []
    for light in lights:
        neutral, matrix = np.asarray(light["neutral"]), np.asarray(light["matrix"])
        if (neutral.shape != (3,) or not np.isfinite(neutral).all()
                or np.any(neutral < .15) or np.any(neutral > 5)
                or abs(neutral[1] - 1) > .001 or matrix.shape != (3, 3)
                or not np.isfinite(matrix).all() or np.max(np.abs(matrix)) > 5
                or not np.allclose(matrix.sum(axis=1), 1, atol=.025)):
            raise ValueError("invalid illuminant")
        neutrals.append(neutral)
    if len(neutrals) == 2 and np.linalg.norm(np.log(neutrals[0] / neutrals[1])) < .05:
        raise ValueError("illuminants too similar")
    for name in ("noise", "read_noise"):
        gains = []
        for fit in p.get(name, []):
            gain = fit["again"]
            if (not isinstance(gain, int) or gain < 0 or gains and gain <= gains[-1]
                    or (name == "noise" and not 0 <= fit["a"] <= .05) or not 0 < fit["b"] <= .02):
                raise ValueError("invalid noise profile")
            gains.append(gain)
    return p


def read_frames(path, width, height, stride, frame_size, count):
    packed = width * 5 // 4
    if (width < 16 or height < 16 or width % 4 or height % 2
            or stride < packed or frame_size < stride * height):
        raise ValueError("invalid packed RGGB10 layout")
    with open(path, "rb") as stream:
        length = os.fstat(stream.fileno()).st_size
        n, extra = divmod(length, frame_size)
        if extra or not n:
            raise ValueError("incomplete RAW capture")
        stream.seek(max(0, n - count) * frame_size)
        frames = []
        for _ in range(min(n, count)):
            data = stream.read(frame_size)
            if len(data) != frame_size:
                raise ValueError("short RAW read")
            groups = (np.frombuffer(data, np.uint8, count=stride * height)
                      .reshape(height, stride)[:, :packed].reshape(height, width // 4, 5))
            out = np.empty((height, width), np.uint16)
            for k in range(4):
                out[:, k::4] = groups[..., k]
                out[:, k::4] <<= 2
                out[:, k::4] |= (groups[..., 4] >> (2*k)) & 3
            frames.append(out)
    return frames


def normalize(raw, p):
    out = raw.astype(np.float32)
    for i, black in enumerate(p["black"]):
        plane = out[i//2::2, i%2::2]
        plane -= black
        plane /= p["white"] - black
    return out


def guide(raw):
    return (raw[0::2, 1::2] + raw[1::2, 0::2]) * .5


def noise_model(raw, p, again, dgain):
    """Variance a*S+b in normalized RAW. Blind estimate if no flat-pair fit."""
    fits = p.get("noise", [])
    if fits and again is not None and dgain in (None, 256):
        x = [fit["again"] for fit in fits]
        return tuple(float(np.interp(again, x, [f[k] for f in fits])) for k in ("a", "b"))
    a, b = [], []
    for i in (1, 2):
        g = raw[i//2::2, i%2::2]
        # Diagonal second difference cancels first-order gradients. Estimate per
        # signal band, using flat neighbourhoods; bias toward under-denoising.
        tl, tr, bl, br = g[:-2:3, :-2:3], g[:-2:3, 1:-1:3], g[1:-1:3, :-2:3], g[1:-1:3, 1:-1:3]
        level = (tl + tr + bl + br) * .25
        residual = np.abs(tl - tr - bl + br)
        gradient = np.maximum(np.abs(tl + tr - bl - br), np.abs(tl + bl - tr - br))
        xs, ys = [], []
        for lo, hi in ((-.04, .018), (.018, .055), (.055, .14), (.14, .32), (.32, .7)):
            mask = (level >= lo) & (level < hi)
            if np.count_nonzero(mask) < 80:
                continue
            flat = mask & (gradient <= np.quantile(gradient[mask], .45))
            xs.append(float(np.median(level[flat])))
            ys.append(float((np.median(residual[flat]) / 1.349) ** 2))
        if len(xs) >= 2:
            slope = float(np.polyfit(xs, ys, 1)[0])
            a.append(np.clip(slope, .00004, .012))
            b.append(min(ys[0], max(ys[0] - a[-1] * xs[0], 0)))
        elif xs:
            b.append(max(0, ys[0] - .00035 * max(0, xs[0])))
    read_fit = p.get("read_noise", [])
    intercept = float(np.clip(np.median(b) if b else .00001, .0000007, .0025))
    if read_fit and again is not None and dgain == 256:
        intercept = float(np.interp(again, [f["again"] for f in read_fit], [f["b"] for f in read_fit]))
    return (float(np.median(a)) if a else .00035, intercept)


def registration(ref, src, limit=12):
    """Bounded global translation of CFA cells; reject ambiguous matches."""
    limit = min(limit, min(ref.shape)//6)
    if not limit:
        return None
    hh, ww = ref.shape
    step = max(1, min(hh, ww) // 150)
    core = ref[limit:hh-limit:step, limit:ww-limit:step].copy()
    core -= core.mean()
    energy = np.mean(core * core)
    edge = (np.mean(np.abs(np.diff(core, axis=0))) + np.mean(np.abs(np.diff(core, axis=1))))
    if energy < 1e-6 or edge < .001:
        return None

    def score(y, x):
        crop = src[limit+y:hh-limit+y:step, limit+x:ww-limit+x:step]
        cm = crop.mean()
        norm = energy * np.mean((crop - cm)**2)
        if norm <= 1e-12:
            return -1.
        return float(np.mean(core * (crop - cm)) / math.sqrt(norm))

    # Sampling the entire search at integer CFA shifts avoids FFT wrap and
    # aliasing from registering differently phased red/blue samples.
    scores = np.array([[score(y, x) for x in range(-limit, limit+1)]
                       for y in range(-limit, limit+1)])
    y, x = np.unravel_index(scores.argmax(), scores.shape)
    best = scores[y, x]
    scores_far = scores.copy()
    scores_far[max(0, y-1):y+2, max(0, x-1):x+2] = -1
    if (best < .68 or best - scores_far.max() < .0025
            or not 0 < y < 2*limit or not 0 < x < 2*limit):
        return None

    def peak(left, center, right):
        curvature = left - 2*center + right
        return float(np.clip(.5*(left-right) / curvature, -.5, .5)) if curvature < -1e-6 else 0.
    return (y-limit + peak(scores[y-1, x], best, scores[y+1, x]),
            x-limit + peak(scores[y, x-1], best, scores[y, x+1]))


def warp(plane, dy, dx):
    """Bilinear translation within one CFA phase, clamped at the border."""
    h, w = plane.shape
    iy, ix = math.floor(dy), math.floor(dx)
    fy, fx = dy-iy, dx-ix
    y0 = np.clip(np.arange(h)+iy, 0, h-1)
    y1 = np.clip(np.arange(h)+iy+1, 0, h-1)
    x0 = np.clip(np.arange(w)+ix, 0, w-1)
    x1 = np.clip(np.arange(w)+ix+1, 0, w-1)
    return ((plane[y0[:, None], x0] * (1-fx) + plane[y0[:, None], x1] * fx) * (1-fy)
            + (plane[y1[:, None], x0] * (1-fx) + plane[y1[:, None], x1] * fx) * fy)


def stencil(a, terms, pad=2):
    h, w = a.shape
    edge = np.pad(a, pad, mode="reflect")
    out = np.zeros_like(a)
    for dy, dx, k in terms:
        if k == 1:
            out += edge[pad+dy:pad+dy+h, pad+dx:pad+dx+w]
        else:
            out += k * edge[pad+dy:pad+dy+h, pad+dx:pad+dx+w]
    return out


CROSS = ((-1, 0), (1, 0), (0, -1), (0, 1))
DIAG = ((-1, -1), (-1, 1), (1, -1), (1, 1))


def smooth(a):
    return stencil(a, [(0, 0, .25)] + [(y, x, .125) for y, x in CROSS]
                   + [(y, x, .0625) for y, x in DIAG], pad=1)


def dilate(mask, radius):
    h, w = mask.shape
    p = np.pad(mask, ((radius, radius), (0, 0)))
    rows = np.logical_or.reduce([p[i:i+h] for i in range(2*radius+1)])
    p = np.pad(rows, ((0, 0), (radius, radius)))
    return np.logical_or.reduce([p[:, i:i+w] for i in range(2*radius+1)])


def sharpness(g, noise):
    # Suppress flat shot/read noise before ranking in a common central crop.
    y, x = np.array(g.shape) // 8
    z = smooth(g[y:g.shape[0]-y, x:g.shape[1]-x])
    delta = np.abs(z[:, 1:] - z[:, :-1])
    return float(np.quantile(delta, .88)) / math.sqrt(noise[1] + noise[0]*max(.01, z.mean()))


def merge_burst(frames, noise):
    """Align, then reject locally. An unreliable region is exactly the anchor."""
    guides = [guide(raw) for raw in frames]
    ranked = [sharpness(g, noise) for g in guides]
    anchor = int(np.argmax(ranked))
    ref = frames[anchor]
    ref_g = guides[anchor]
    a, b = noise
    h, w = ref_g.shape
    g_low = smooth(ref_g)
    sigma = np.sqrt(a * np.maximum(g_low, 0) + b)
    # An alignment error is most visible on texture; never rely on the motion
    # mask alone where either exposure is saturated or WB can amplify residuals.
    grad = stencil(g_low, [(0, 0, 4)] + [(y, x, -1) for y, x in CROSS], pad=1)
    tolerance = .005 + 1.35 * sigma + .18 * np.abs(grad)
    accum, weights = None, None
    accepted = 0
    for i, src in enumerate(frames):
        if i == anchor or ranked[i] < .68 * ranked[anchor]:
            continue
        offset = registration(ref_g, guides[i])
        if offset is None:
            continue
        dy, dx = offset
        diff = smooth(warp(guides[i], dy, dx)) - g_low
        reject = np.abs(diff) > tolerance
        warped = []
        for k in range(4):
            plane = ref[k//2::2, k%2::2]
            p = warp(src[k//2::2, k%2::2], dy, dx)
            warped.append(p)
            # Checks all four Bayer planes, including chromatic motion at the
            # same green luminance and differences at clipping boundaries.
            reject |= np.abs(smooth(p-plane)) > (1.45*tolerance)
            reject |= (p > .98) | (plane > .98)
        reject = dilate(reject, 3)
        margin = math.ceil(max(abs(dy), abs(dx))) + 3
        reject[:margin] = reject[-margin:] = True
        reject[:, :margin] = reject[:, -margin:] = True
        if np.count_nonzero(reject) > .88 * reject.size:
            continue
        weight = np.clip(1 - (np.abs(diff) / tolerance)**2, 0, 1)
        weight *= ~reject
        # A fractional shift interpolates detail as well as noise. Keep the
        # sharp anchor dominant at strong edges; allow full weights in shadows.
        weight *= 1 / (1 + (np.abs(grad) / (.014 + 3*sigma))**2)
        if accum is None:
            accum, weights = ref.copy(), np.ones((h, w), np.float32)
        weights += weight
        for k in range(4):
            accum[k//2::2, k%2::2] += weight * warped[k]
        accepted += 1
    if accum is None:
        return ref, anchor, 0, 0.
    for k in range(4):
        accum[k//2::2, k%2::2] /= weights
    return accum, anchor, accepted, float(np.mean(weights > 1.01))


def merge_long_exposure(ref, long, ratio, noise):
    """Long-exposure shadows on a short anchor. Never blend incompatible edges."""
    if not 1.5 <= ratio <= 8 or long.shape != ref.shape:
        raise ValueError("invalid exposure bracket")
    ref_g, long_g = guide(ref), guide(long)
    ref_low, long_low = smooth(ref_g), smooth(long_g)
    p_ref = np.quantile(ref_low[::4, ::4], [.5, .99, .999])
    p_long = np.quantile(long_low[::4, ::4], [.5, .99, .999])
    if p_long[1] < .007 or p_long[1] < 1.22 * max(.002, p_ref[1]):
        return ref, "short", 0.
    long_norm = long / ratio
    offset = registration(ref_g, long_g / ratio)
    if offset is None:
        # There is no usable image to anchor in the short exposure. A single
        # long frame can reveal structure without creating double contours.
        if p_ref[2] < .007 and p_long[1]-p_long[0] > .005 and p_long[2] < .70:
            return long, "long-only", 1.
        return ref, "short", 0.
    dy, dx = offset
    settled = smooth(warp(long_g / ratio, dy, dx))
    a, b = noise
    sigma = np.sqrt(a*np.maximum(ref_low, 0) + b)
    edge = np.abs(stencil(ref_low, [(0, 0, 4)] + [(y, x, -1) for y, x in CROSS], pad=1))
    tolerance = .002 + 1.7 * sigma + .08 * edge
    delta = np.abs(settled-ref_low)
    reject = delta > tolerance
    warped = []
    for k in range(4):
        plane = ref[k//2::2, k%2::2]
        p = warp(long_norm[k//2::2, k%2::2], dy, dx)
        warped.append(p)
        reject |= (p*ratio > .91) | (plane > .80)
        reject |= np.abs(smooth(p-plane)) > 1.4*tolerance
    reject = dilate(reject, 3)
    margin = math.ceil(max(abs(dy), abs(dx))) + 3
    reject[:margin] = reject[-margin:] = True
    reject[:, :margin] = reject[:, -margin:] = True
    weight = .89 * np.clip(1-(delta/tolerance)**2, 0, 1)
    weight *= ~reject
    weight *= np.clip((.24-ref_low)/.16, 0, 1)
    weight *= 1 / (1 + (edge/(.008 + 3*sigma))**2)
    coverage = float(np.mean(weight > .1))
    if coverage < .1:
        return ref, "short", 0.
    out = np.empty_like(ref)
    for k in range(4):
        plane = ref[k//2::2, k%2::2]
        out[k//2::2, k%2::2] = plane + (warped[k]-plane)*weight
    return out, "blended", coverage


# Malvar, He & Cutler's 5x5 linear filters, expressed in sensor coordinates.
# Reference: https://www.ipol.im/pub/art/2011/g_mhcd/
G_AT_RB = [(0, 0, 4/8)] + [(2*y, 2*x, -1/8) for y, x in CROSS] + [(y, x, 2/8) for y, x in CROSS]
OPPOSITE = [(0, 0, 6/8)] + [(2*y, 2*x, -1.5/8) for y, x in CROSS] + [(y, x, 2/8) for y, x in DIAG]
HORIZONTAL = ([(0, 0, 5/8), (0, -1, 4/8), (0, 1, 4/8), (0, -2, -1/8),
               (0, 2, -1/8), (-2, 0, .5/8), (2, 0, .5/8)] + [(y, x, -1/8) for y, x in DIAG])


def demosaic(raw):
    h, w = raw.shape
    rgb = np.empty((3, h, w), np.float32)
    for y in range(0, h, 96):  # even rows, two-row CFA halo, bounded scratch
        end = min(h, y + 96)
        lo = max(0, y - 2)
        tile = raw[lo:min(h, end+2)]
        offsets = slice(y-lo, end-lo)
        r, g, b = rgb[:, y:end]
        view = raw[y:end]
        g[:] = stencil(tile, G_AT_RB)[offsets]
        g[0::2, 1::2] = view[0::2, 1::2]
        g[1::2, 0::2] = view[1::2, 0::2]
        q = stencil(tile, OPPOSITE)[offsets]
        r[1::2, 1::2], b[0::2, 0::2] = q[1::2, 1::2], q[0::2, 0::2]
        q = stencil(tile, HORIZONTAL)[offsets]
        r[0::2, 1::2], b[1::2, 0::2] = q[0::2, 1::2], q[1::2, 0::2]
        q = stencil(tile, [(x, y, k) for y, x, k in HORIZONTAL])[offsets]
        r[1::2, 0::2], b[0::2, 1::2] = q[1::2, 0::2], q[0::2, 1::2]
        r[0::2, 0::2], b[1::2, 1::2] = view[0::2, 0::2], view[1::2, 1::2]
    return rgb


def correct_raw(raw, p, noise, hot_pixels=True):
    """Repair impulse defects on the same CFA phase and apply flat-field data."""
    a, b = noise
    for k in range(4):
        plane = raw[k//2::2, k%2::2]
        if hot_pixels:
            for y in range(1, plane.shape[0]-1, 64):
                end = min(y+64, plane.shape[0]-1)
                # Median of nearest same-colour neighbours, but only replace
                # isolated positives well outside their range.
                near = np.stack((plane[y-1:end-1, 1:-1], plane[y+1:end+1, 1:-1],
                                 plane[y:end, :-2], plane[y:end, 2:]))
                hi, lo = near.max(axis=0), near.min(axis=0)
                center = plane[y:end, 1:-1]
                defect = ((center-hi > .018+8*np.sqrt(a*np.maximum(hi, 0)+b))
                          & (hi-lo < .012+4*np.sqrt(a*np.maximum(lo, 0)+b)))
                center[defect] = np.median(near[:, defect], axis=0)
        if "lsc" in p:
            grid = Image.fromarray(np.asarray(p["lsc"][k], np.float32))
            gain = np.asarray(grid.resize(plane.shape[::-1], Image.Resampling.BILINEAR))
            plane *= gain


def illuminant(raw, p):
    lights = p["illuminants"]
    # A sparse CFA sample avoids texture bias from demosaicing and rejects
    # dark/clipped pixels. Prefer near-neutral candidates, not the dominant hue.
    r, g1, g2, b = (raw[k//2::8, k%2::8] for k in range(4))
    g = (g1 + g2) * .5
    camera = np.array([np.log(np.maximum(r, .003)/np.maximum(g, .003)),
                       np.log(np.maximum(b, .003)/np.maximum(g, .003))])
    n0 = np.log(np.asarray(lights[0]["neutral"], np.float32)[[0, 2]])
    neutral = n0.copy()
    valid = (g > .028) & (g < .86) & (r > .01) & (r < .94) & (b > .009) & (b < .94)
    alpha = 0.
    if len(lights) > 1:
        direction = np.log(np.asarray(lights[1]["neutral"], np.float32)[[0, 2]]) - n0
    else:
        # Uncalibrated default: allow common daylight-to-warm changes, but
        # preserve the hue of scenes with no credible neutrals.
        direction = np.array([.50, -.82], np.float32)
    if valid.any():
        pixels = camera[:, valid].T
        u = np.clip(((pixels-n0)*direction).sum(axis=1)/(direction @ direction), -.35, 1.2)
        nearest = n0 + u[:, None]*direction
        distance = np.linalg.norm(pixels-nearest, axis=1)
        good = distance < .26
        if np.count_nonzero(good) >= max(24, .035*len(good)):
            values = pixels[good]
            estimate = np.median(values, axis=0)
            alpha = float(np.clip(np.dot(estimate-n0, direction) / (direction @ direction), 0, 1))
            estimate = n0 + u[good].mean()*direction + np.clip(estimate - np.median(nearest[good], axis=0), -.14, .14)
            confidence = min(1., np.count_nonzero(good) / max(50, .25*len(good)))
            neutral = n0 + confidence*(estimate-n0)
    matrix = np.array(lights[0]["matrix"], np.float32)
    if len(lights) > 1:
        matrix += alpha*(np.array(lights[1]["matrix"], np.float32)-matrix)
    return np.array([np.exp(-neutral[0]), 1, np.exp(-neutral[1])], np.float32), matrix


def render(raw, p, noise, burst=False, dark=False, sensor_clipped=None, exposure_scale=1.):
    wb, matrix = illuminant(raw, p)
    # Use a green percentile for exposure (before rendering/WB). Goal is a
    # normal midtone; placing the hottest pixel at white burns colour/light.
    g = guide(raw)[::4, ::4]
    mid, hi = np.quantile(g, [.65, .995])
    gain = float(np.clip(min(.22/max(mid, .004), 1.8/max(hi, .004)),
                         .55, 8.*exposure_scale if dark else 4.))
    # Attenuation of single-channel saturation using the encoded CFA clipping
    # ceiling (before WB). Feather it across the demosaic footprint below.
    clipped = sensor_clipped if sensor_clipped is not None else clipping(raw)
    rgb = demosaic(raw)
    a, b = noise
    h, w = raw.shape
    output = np.empty((h, w, 3), np.uint8)
    codes = np.linspace(0, 1, 4097, dtype=np.float32)
    lut = np.floor(255 * np.where(codes <= .0031308, 12.92*codes,
                                 1.055*codes**(1/2.4)-.055) + .5).astype(np.uint8)
    for y in range(0, h, 96):
        end = min(h, y+96)
        lo, top = max(0, y-2), min(h, end+2)
        r, green, blue = rgb[:, lo:top]
        signal = np.maximum(green, 0)
        variance = a*signal+b
        # Noise-profiled multiscale behaviour: smooth small differences, retain
        # strong chroma edges and fine luminance detail. Keep it conservative
        # around a motion-fallback area in a merged burst.
        sigma = np.sqrt(variance)
        if "lsc" in p:
            # Shading amplifies noise as well as signal; use a conservative
            # scalar floor here (per-pixel propagation would cost a CFA buffer).
            sigma *= 1.25
        strength = .72 if burst else 1.
        detail = green-smooth(green)
        luminance_weight = np.clip((2.2*sigma - np.abs(detail))/(2.2*sigma+.0001), 0, 1)
        denoised = green - .55*strength*luminance_weight*detail
        # Small bounded detail recovery without sharpening noise in dark areas.
        denoised += np.clip(detail, -.055, .055)*.14*(1-luminance_weight)*np.clip(signal*9, 0, 1)
        channels = []
        for channel in (r, blue):
            chroma = channel-green
            soft = smooth(chroma)
            diff = chroma-soft
            weight = np.clip((3.6*sigma - np.abs(diff))/(2.7*sigma+.0001), 0, 1)
            channels.append(denoised + chroma - .84*strength*weight*diff)
        camera = [channels[0]*wb[0], denoised, channels[1]*wb[2]]
        linear = [sum(k*c for k, c in zip(row, camera)) for row in matrix]
        luma = np.maximum(sum(k*c for k, c in zip(WEIGHTS, linear)), 0)
        # Use a luminance shoulder and a neutral-axis gamut compression rather
        # than per-channel clipping. Fade colour only near actual RAW clipping.
        shoulder = .62
        lum = luma*gain
        high = np.maximum(lum-shoulder, 0)
        tone = np.minimum(lum, shoulder) + (1-shoulder)*high/(high + 1-shoulder)
        s = tone / np.maximum(lum, 1e-6) * gain
        peak = np.maximum.reduce(linear)
        floor = np.minimum.reduce(linear)
        chroma_limit = np.minimum(1, np.minimum((1-tone)/np.maximum((peak-luma)*s, 1e-6),
                                                tone/np.maximum((luma-floor)*s, 1e-6)))
        local_clip = clipped[lo//2:top//2].repeat(2, axis=0).repeat(2, axis=1).astype(np.float32)
        chroma_limit *= np.maximum(0, 1 - .26 * smooth(local_clip))
        for k, value in enumerate(linear):
            value = tone + (value-luma)*s*chroma_limit
            indices = (np.clip(value[y-lo:end-lo], 0, 1)*4096+.5).astype(np.int32)
            output[y:end, :, k] = lut[indices]
    return output, gain


def clipping(raw):
    h, w = raw.shape
    return (raw > .975).reshape(h//2, 2, w//2, 2).sum(axis=(1, 3), dtype=np.uint8)


def write_jpeg(output, pixels, exif_from=None):
    image = Image.fromarray(pixels)
    exif = Image.Exif()
    if exif_from:
        # The app's preview JPEG provides orientation/date, not trustworthy RAW
        # exposure, dimensions, thumbnail or MakerNote. Read headers only.
        with Image.open(exif_from) as old:
            metadata = old.getexif()
            for key in (271, 272, 274, 306):
                if key in metadata:
                    exif[key] = metadata[key]
            previously = metadata.get_ifd(34665)
            exif[34665] = {k: previously[k] for k in (36867, 36868, 36880, 36881, 36882)
                           if k in previously}
    exif[256], exif[257] = image.size
    exif[34665] = {**exif.get(34665, {}), 40961: 1, 40962: image.width, 40963: image.height}
    try:
        from PIL import ImageCms
        icc_profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    except ImportError:
        icc_profile = None
    image.save(output, "JPEG", quality=94, subsampling=0, exif=exif, icc_profile=icc_profile)


def measure(frames, request):
    """Return aggregate calibration measurements. Never write image data."""
    kind = request["kind"]
    h, w = frames[-1].shape

    def roi(frame, rect):
        x, y, width, height = rect
        if (not all(isinstance(k, int) and k % 2 == 0 for k in rect)
                or x < 0 or y < 0 or width < 12 or height < 12 or x+width > w or y+height > h):
            raise ValueError("ROI must be inside the frame, even-aligned and at least 12x12")
        cropped = frame[y:y+height, x:x+width]
        return [cropped[k//2::2, k%2::2] for k in range(4)]

    def medians(rect):
        return [float(x) for x in np.median([[np.median(v) for v in roi(frame, rect)]
                                            for frame in frames], axis=0)]

    if kind == "chart":
        return {"patches_raw": [medians(rect) for rect in request["patches"]]}
    if kind == "flat":
        nx, ny = request.get("grid", [9, 7])
        if not all(3 <= n <= 31 and n % 2 for n in (nx, ny)):
            raise ValueError("flat grid dimensions must be odd, in [3,31]")
        width, height = 2*(w//(6*nx)), 2*(h//(6*ny))
        patches = [[medians([2*int((x+.5)*w/nx/2)-width//2//2*2,
                             2*int((y+.5)*h/ny/2)-height//2//2*2, width, height])
                    for x in range(nx)] for y in range(ny)]
        return {"flat": np.asarray(patches).transpose(2, 0, 1).tolist()}
    rect = request.get("roi", [0, 0, w, h])
    if kind in ("dark", "white", "levels"):
        values = [np.asarray([np.quantile(v, [.01, .5, .99]) for v in roi(frame, rect)])
                  for frame in frames]
        result = np.median(values, axis=0)
        return {"p01": result[:, 0].tolist(), "p50": result[:, 1].tolist(), "p99": result[:, 2].tolist()}
    if kind == "noise":
        if len(frames) < 2:
            raise ValueError("need two frames at identical exposure")
        prev, last = (roi(frame, rect) for frame in frames[-2:])
        mean = np.mean([np.mean(f[k]) for f in (prev, last) for k in (1, 2)])
        variance = np.mean([np.var(last[k].astype(np.float32)-prev[k]) for k in (1, 2)])
        return {"mean_green_code": float(mean), "difference_variance": float(variance)}
    raise ValueError("unknown statistics kind")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("raw")
    ap.add_argument("jpeg")
    ap.add_argument("width", type=int, nargs="?", default=2528)
    ap.add_argument("height", type=int, nargs="?", default=1896)
    ap.add_argument("--stride", type=int)
    ap.add_argument("--frame-size", type=int)
    ap.add_argument("--mode", choices=("auto", "single", "night"), default="auto")
    ap.add_argument("--profile")
    ap.add_argument("--again", type=int)
    ap.add_argument("--dgain", type=int)
    ap.add_argument("--exif-from")
    ap.add_argument("--measure", help="JSON request for aggregate calibration statistics instead of JPEG")
    ap.add_argument("--long-raw", help="optional same-gain RAW captured with a longer exposure")
    ap.add_argument("--long-ratio", type=float, default=1.)
    ap.add_argument("--report-levels", action="store_true", help="print quantiles of signal above black")
    opt = ap.parse_args()
    try:
        base = time.monotonic()
        filename = opt.profile or DEFAULT_PROFILE
        stride = opt.stride if opt.stride is not None else opt.width*5//4
        frame_size = opt.frame_size if opt.frame_size is not None else stride*opt.height
        if opt.measure:
            with open(opt.measure) as stream:
                request = json.load(stream)
            frames = read_frames(opt.raw, opt.width, opt.height, stride, frame_size, 3)
            result = measure(frames, request)
            result.update(size=[opt.width, opt.height], again=opt.again, dgain=opt.dgain)
            print(json.dumps(result))
            return
        p = profile_load(filename, opt.width, opt.height) if opt.profile or os.path.exists(filename) else FALLBACK
        captured = read_frames(opt.raw, opt.width, opt.height, stride, frame_size, 1)
        raw = normalize(captured[0], p)
        del captured
        noise = noise_model(raw, p, opt.again, opt.dgain)
        overview = guide(raw)[::4, ::4]
        if opt.report_levels:
            levels = np.quantile(overview, [.5, .90, .99]) * (p["white"]-np.mean(p["black"][1:3]))
            print("maple-develop: short green above black p50/p90/p99="
                  + "/".join(f"{x:.2f}" for x in levels))
        dark = (np.quantile(overview, .70) < .105
                and (noise[0]*.08+noise[1] > .000025 or np.quantile(overview, .90) < .085))
        unpack_time = time.monotonic() - base
        accepted, coverage, anchor, used = 0, 0., 0, 1
        merge_start = time.monotonic()
        if opt.mode == "night" or (opt.mode == "auto" and dark):
            captured = read_frames(opt.raw, opt.width, opt.height, stride, frame_size, 3)
            used = len(captured)
            if used > 1:
                frames = [normalize(frame, p) for frame in captured[:-1]] + [raw]
                del captured
                raw, anchor, accepted, coverage = merge_burst(frames, noise)
                del frames
        outcome, long_coverage, exposure_scale = "off", 0., 1.
        if opt.long_raw and opt.mode != "single":
            try:
                longer = read_frames(opt.long_raw, opt.width, opt.height, stride, frame_size, 1)
                long = normalize(longer[0], p)
                del longer
                if opt.report_levels:
                    levels = np.quantile(guide(long)[::4, ::4], [.5, .90, .99])
                    levels *= p["white"]-np.mean(p["black"][1:3])
                    print("maple-develop: long green above black p50/p90/p99="
                          + "/".join(f"{x:.2f}" for x in levels))
                raw, outcome, long_coverage = merge_long_exposure(raw, long, opt.long_ratio, noise)
                if outcome == "blended" and long_coverage > .35:
                    exposure_scale = min(2., opt.long_ratio)
                del long
            except (OSError, ValueError) as exc:
                print(f"maple-develop: long exposure rejected: {exc}", file=sys.stderr)
        merge_time = time.monotonic() - merge_start
        develop_start = time.monotonic()
        clipped = clipping(raw)
        correct_raw(raw, p, noise)
        pixels, gain = render(raw, p, noise, burst=bool(accepted), dark=bool(dark or opt.mode == "night"),
                              sensor_clipped=clipped, exposure_scale=exposure_scale)
        develop_time = time.monotonic() - develop_start
        encode_start = time.monotonic()
        write_jpeg(opt.jpeg, pixels, opt.exif_from)
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        rss_mib = rss / (1024**2 if sys.platform == "darwin" else 1024)
        print(f"maple-develop: mode={'night' if used > 1 else 'single'} inputs={used} "
              f"anchor={anchor} merged={accepted} coverage={coverage:.2f} gain={gain:.2f} "
              f"long={outcome} long_coverage={long_coverage:.2f} "
              f"unpack={unpack_time:.2f}s merge={merge_time:.2f}s "
              f"render={develop_time:.2f}s jpeg={time.monotonic()-encode_start:.2f}s "
              f"peak_rss={rss_mib:.0f}MiB profile={'local' if p is not FALLBACK else 'fallback'}")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f"maple-develop: {exc}")


if __name__ == "__main__":
    main()
