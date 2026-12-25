"""Fullscreen look generated from the track's cover: a Gaussian-style backdrop and a palette."""
import colorsys

from .compat import jarray, jclass, jint
from .safe import tolerated

_N = 20  # the backdrop is a blur: a tiny grid looks the same and costs a sixth of the Python work


def _signed(c):
    c &= 0xFFFFFFFF
    return c - 0x100000000 if c & 0x80000000 else c


def _rgb(h, s, v):
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, s, v)
    return _signed(0xFF000000 | (int(r * 255) << 16) | (int(g * 255) << 8) | int(b * 255))


def _box(px, r):
    """One box-blur pass over rows, returned transposed (two calls = both directions).
    Prefix sums make each row linear instead of window-sized."""
    out = [None] * (_N * _N)
    for y in range(_N):
        row = px[y * _N:(y + 1) * _N]
        pr, pg, pb = [0], [0], [0]
        for c in row:
            pr.append(pr[-1] + c[0])
            pg.append(pg[-1] + c[1])
            pb.append(pb[-1] + c[2])
        for x in range(_N):
            lo, hi = max(0, x - r), min(_N, x + r + 1)
            n = hi - lo
            out[x * _N + y] = ((pr[hi] - pr[lo]) // n, (pg[hi] - pg[lo]) // n, (pb[hi] - pb[lo]) // n)
    return out


def tone(c):
    """Keep the hue but compress anything bright into a deep shade."""
    r, g, b = c
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    if lum <= 48:
        return c
    k = (48 + (lum - 48) * 0.16) / lum
    mid = lum * k
    return tuple(max(0, min(255, int(mid + (v * k - mid) * 1.3))) for v in (r, g, b))


def palette(px):
    bins = [[0.0, 0.0, 0.0] for _ in range(18)]  # weight, saturation sum, value sum
    hues = [0.0] * 18
    for r, g, b in px:
        h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
        wt = s * s * v
        if wt < 0.03:
            continue
        i = int(h * 18) % 18
        bins[i][0] += wt
        bins[i][1] += s * wt
        bins[i][2] += v * wt
        hues[i] += h * wt
    order = sorted((i for i in range(18) if bins[i][0] > len(px) / 2304.0), key=lambda i: -bins[i][0])
    if not order:  # black-and-white cover: stay neutral
        return {"bg": _rgb(0, 0, 0.09), "text": _rgb(0, 0, 0.97), "sub": _rgb(0, 0, 0.7),
                "acc": _rgb(0, 0, 0.88), "tones": [_rgb(0, 0, 1.0), _rgb(0, 0, 0.8), _rgb(0, 0, 0.62)]}
    picks = []
    for i in order:
        h = hues[i] / bins[i][0]
        if all(min(abs(h - q[0]), 1 - abs(h - q[0])) > 0.09 for q in picks):
            picks.append((h, bins[i][1] / bins[i][0]))
        if len(picks) == 3:
            break
    h, s = picks[0]
    s = min(0.7, max(0.35, s))
    tones = [_rgb(a, min(0.75, max(0.3, b)), 1.0) for a, b in picks]
    tones.append(_rgb(h, 0.14, 1.0))
    return {"bg": _rgb(h, min(0.6, s), 0.14), "text": _rgb(h, 0.05, 1.0), "sub": _rgb(h, 0.18, 0.78),
            "acc": _rgb(h, s, 0.97), "tones": tones}


def sample(bmp):
    """The cover as _N x _N (r, g, b) tuples. Cheap (Java does the scaling): safe on the UI thread."""
    with tolerated():
        B = jclass("android.graphics.Bitmap")
        cfg = jclass("android.graphics.Bitmap$Config").ARGB_8888
        src = bmp.copy(cfg, False) if str(bmp.getConfig()) == "HARDWARE" else bmp  # no full-size copy
        small = B.createScaledBitmap(src, _N, _N, True)
        arr = jarray(jint)(_N * _N)
        small.getPixels(arr, 0, _N, 0, 0, _N, _N)
        return [((c >> 16) & 255, (c >> 8) & 255, c & 255) for c in list(arr)]
    return None


def render_px(px):
    """(blurred bitmap, palette) from sample() output. The heavy part: run it off the UI thread."""
    with tolerated():
        B = jclass("android.graphics.Bitmap")
        cfg = jclass("android.graphics.Bitmap$Config").ARGB_8888
        pal = palette(px)
        for _ in range(2):
            px = _box(_box(px, 2), 2)
        px = [tone(c) for c in px]
        out = jarray(jint)([_signed(0xFF000000 | (r << 16) | (g << 8) | b) for r, g, b in px])
        soft = B.createBitmap(_N, _N, cfg)
        soft.setPixels(out, 0, _N, 0, 0, _N, _N)
        mid = B.createScaledBitmap(soft, _N * 3, _N * 3, True)  # two native steps: smoother than one big one
        return B.createScaledBitmap(mid, 240, 240, True), pal
    return None


def render(bmp):
    """(blurred bitmap, palette) from a cover bitmap, or None."""
    px = sample(bmp)
    return render_px(px) if px else None
