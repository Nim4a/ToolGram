"""Letter-by-letter lyric animation.

As each letter is sung, a bright copy of it "comes up" (fades in with a tiny rise) over the dim line, spread across the time its word is sung. A soft white halo
rides along. Everything runs on view
property animators, so there is no per-frame Python. Overlays live in lyr_col's ViewOverlay, so they
scroll with the lyrics and never touch the layout.
"""
import re
from bisect import bisect_right
from .compat import jarray, jclass, jfloat, jint
from .lyrics import _lyr_word_ends
from .safe import tolerated

_AHEAD = 280  # ms: letters are armed this far ahead and fire on their own GPU timeline (no tick jitter)
_PAD = 14     # dp of padding around each overlay letter so the glow is not clipped


def on(own):
    return True


def _f(v):
    return jfloat(v) if jfloat is not None else v


def _alpha(own, c, a):
    return own._lyr_argb((int(c) & 0x00FFFFFF) | (int(a) << 24))


def usable(own, idx):
    """Overlay words need an LTR, non-Arabic-script line whose text layout exists."""
    try:
        return (on(own) and not own.lyr_rtl[idx] and not own.lyr_pers[idx]
                and own.lyr_views[idx].getLayout() is not None)
    except Exception:
        return False


def base_glow(own, tv, strong):
    """White halo on the whole line, only for lines that cannot use the letter overlays."""
    with tolerated():
        if strong:
            tv.setShadowLayer(_f(float(own.dp(10))), _f(0.0), _f(0.0), _alpha(own, 0xFFFFFF, 0x99))


def clear_extras(tv):
    with tolerated():
        tv.setShadowLayer(_f(0.0), _f(0.0), _f(0.0), 0)


def _state(own):
    return own.__dict__.get("_fx")


def begin(own, idx):
    """Plan the reveal for the line that just became active. False = classic fill.

    Every word's letters are spread over the time that word is actually sung, so a long held word
    wipes slowly and a quick one wipes quickly."""
    fade(own)
    if not usable(own, idx):
        return False
    line = own.lyr_data["lines"][idx]
    if not line["w"]:
        return False  # line-synced only: no faked per-letter sweep, the line just lights up
    text = line["text"] or "♪"
    ts = own.lyr_data["_ts"]
    t0 = ts[idx]
    end = ts[idx + 1] if idx + 1 < len(ts) else t0 + 4000
    items = []  # (time, char index, fade ms)

    def spread(ids, a, span):
        step = span / len(ids)
        dur = int(max(180, min(step * 3, 800)))
        items.extend((a + step * j, c, dur) for j, c in enumerate(ids))

    if line["w"]:
        ws, s = line["w"], 0
        for k, e in enumerate(_lyr_word_ends(line)):
            e = max(s, e)
            ids = [c for c in range(s, e) if not text[c].isspace()]
            if ids:
                a = ws[k][0]
                te = ws[k + 1][0] if k + 1 < len(ws) else end
                spread(ids, a, min(max(te - a, 80), 3000) * 0.92)
            s = e
    items.sort()
    own._fx = {"idx": idx, "times": [i[0] for i in items], "chars": [i[1] for i in items],
               "durs": [i[2] for i in items], "ovs": {}, "shown": 0}
    return bool(items)


def active(own, idx):
    st = _state(own)
    return st if (st and st["idx"] == idx) else None


def _xy(tv, lay, c, pad, base):
    ln = int(lay.getLineForOffset(c))
    x = int(tv.getLeft()) + int(tv.getCompoundPaddingLeft()) + int(float(lay.getPrimaryHorizontal(c))) - pad
    y = int(tv.getTop()) + int(tv.getCompoundPaddingTop()) + int(lay.getLineBaseline(ln)) - base
    return x, y


def _geom(tv, lay):
    return (int(tv.getLeft()), int(tv.getTop()), int(tv.getWidth()), int(tv.getHeight()), int(lay.getLineCount()))


def sync(own, force=False):
    """Re-seat every live letter on the line's CURRENT geometry.

    Overlays are absolute positions inside lyr_col's ViewOverlay, so when the column re-lays out after they
    were placed (the previous line shrinking, this line re-wrapping, fonts loading, fullscreen toggles) the
    early letters stayed behind as a ghost copy of the line. Runs from a layout listener and every tick."""
    st = _state(own)
    if not st or not st["ovs"]:
        return
    with tolerated():
        tv = own.lyr_views[st["idx"]]
        lay = tv.getLayout()
        if lay is None:
            return
        g = _geom(tv, lay)
        if not force and st.get("geom") == g:
            return
        st["geom"] = g
        pad = own.dp(_PAD)
        for k, ov in list(st["ovs"].items()):
            x, y = _xy(tv, lay, st["chars"][k], pad, int(ov.getBaseline()))
            ov.layout(x, y, x + int(ov.getMeasuredWidth()) + 0, y + int(ov.getMeasuredHeight()))


def watch(own):
    """Hook lyr_col once so any re-layout re-seats the letters straight away (not only on the next tick)."""
    col = own.lyr_col
    if own.__dict__.get("_fx_col") is col:
        return
    own._fx_col = col
    with tolerated():
        from .android import _layoutchg_proxy
        col.addOnLayoutChangeListener(_layoutchg_proxy()(lambda *a: sync(own)))


def _add(own, st, k, pos):
    """Create the bright, glowing copy of letter k. pos=None lights it instantly; otherwise it fades in
    at its own time on a view animator."""
    c = st["chars"][k]
    tv = own.lyr_views[st["idx"]]
    ch = (own.lyr_data["lines"][st["idx"]]["text"] or "♪")[c]
    lay = tv.getLayout()
    if lay is None:
        return
    dp = own.dp
    pad = dp(_PAD)
    ov = jclass("android.widget.TextView")(own.act)
    ov.setText(ch)
    ov.setTextSize(0, float(tv.getTextSize()))
    ov.setTypeface(tv.getTypeface())
    with tolerated():
        ov.getPaint().setFakeBoldText(bool(tv.getPaint().isFakeBoldText()))
        ov.setLetterSpacing(float(tv.getLetterSpacing()))
    ov.setIncludeFontPadding(bool(tv.getIncludeFontPadding()))
    ov.setSingleLine(True)
    ov.setPadding(pad, pad, pad, pad)
    ov.setTextColor(own._lyr_argb(own.lyr_ct))
    ov.setShadowLayer(_f(float(dp(9))), _f(0.0), _f(0.0), _alpha(own, 0xFFFFFF, 0xCC))
    ov.measure(0, 0)
    w, h = int(ov.getMeasuredWidth()), int(ov.getMeasuredHeight())
    x, y = _xy(tv, lay, c, pad, int(ov.getBaseline()))
    ov.layout(x, y, x + w, y + h)
    late = 0 if pos is None else int(pos - st["times"][k])
    if pos is not None and late < 400:  # arrives (or is arriving) now: fade it in, don't pop
        ov.setAlpha(0.0)
        dur = int(st["durs"][k])
        ov.animate().alpha(1.0).setStartDelay(max(0, -late)).setDuration(
            max(90, dur - max(0, late))).setInterpolator(own._lyr_ease()).start()
    own.lyr_col.getOverlay().add(ov)
    st["ovs"][k] = ov
    st.setdefault("geom", _geom(tv, lay))


def reveal(own, idx, pos):
    """Arm every letter due within the look-ahead window (a seek backwards un-lights the later ones)."""
    st = active(own, idx)
    if not st:
        return
    watch(own)
    sync(own)
    n = bisect_right(st["times"], pos + _AHEAD)
    if n == st["shown"]:
        return
    if n < st["shown"]:
        host = own.lyr_col.getOverlay()
        for k in [k for k in st["ovs"] if k >= n]:
            with tolerated():
                host.remove(st["ovs"].pop(k))
    else:
        with tolerated():
            for k in range(st["shown"], n):
                _add(own, st, k, pos)
    st["shown"] = n


def fade(own, instant=False):
    """Retire the current line's overlays (fade out, or drop at once)."""
    st = own.__dict__.pop("_fx", None)
    if not st:
        return
    host = own.lyr_col.getOverlay()
    for ov in st["ovs"].values():
        def drop(v=ov):
            with tolerated():
                host.remove(v)
        if instant:
            drop()
        else:
            with tolerated():
                ov.animate().cancel()
                ov.animate().alpha(0.0).setStartDelay(0).setDuration(240).withEndAction(own.Run(drop)).start()


reset = lambda own: fade(own, True)


def rebuild(own):
    """Re-lay the overlays after the text size/alignment changed (fullscreen, centre toggle)."""
    st = _state(own)
    if not st:
        return
    idx, shown = st["idx"], st["shown"]
    fade(own, True)
    if begin(own, idx):
        st = own._fx
        with tolerated():
            for k in range(min(shown, len(st["chars"]))):
                _add(own, st, k, None)
        st["shown"] = shown


def rebuild_later(own):
    with tolerated():
        own.handler.postDelayed(own.Run(lambda: rebuild(own)), 160)
