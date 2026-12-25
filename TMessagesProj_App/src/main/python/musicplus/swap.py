from .android import _cls
from .compat import jarray, jint
from .safe import tolerated

OUT_MS = 100
IN_MS = 200
POP_MS = 260
_gen = {}
_base = {}
_color_anim = {}
_decel = [None]


def _interp():
    if _decel[0] is None:
        _decel[0] = _cls("android.view.animation.DecelerateInterpolator")(1.6)
    return _decel[0]


def _rest_color(tv, key):
    cur = int(tv.getCurrentTextColor()) & 0xFFFFFFFF
    base = _base.get(key)
    if base is None or (cur & 0xFFFFFF) != (base & 0xFFFFFF):
        base = cur | 0xFF000000 if (cur >> 24) == 0 else cur
        _base[key] = base
    return base


def _signed(c):
    c &= 0xFFFFFFFF
    return c - (1 << 32) if c & 0x80000000 else c


def _fade(tv, key, to_c, ms, interp=None):
    old = _color_anim.pop(key, None)
    if old is not None:
        with tolerated():
            old.cancel()
    cur = int(tv.getCurrentTextColor())
    an = _cls("android.animation.ObjectAnimator").ofArgb(
        tv, "textColor", jarray(jint)([jint(cur), jint(_signed(to_c))]))
    an.setDuration(int(ms))
    if interp is not None:
        an.setInterpolator(interp)
    _color_anim[key] = an
    an.start()


def _settle(tv, key, base):
    old = _color_anim.pop(key, None)
    if old is not None:
        with tolerated():
            old.cancel()
    with tolerated():
        tv.setTextColor(_signed(base))
        tv.setAlpha(1.0)
        tv.setTranslationX(0.0)
        tv.setTranslationY(0.0)


def _slide(tv, vertical, v, ms, interp=None, alpha=None):
    a = tv.animate()
    a = a.translationY(float(v)) if vertical else a.translationX(float(v))
    if alpha is not None:
        a = a.alpha(float(alpha))
    a = a.setDuration(ms)
    if interp is not None:
        a = a.setInterpolator(interp)
    return a


def swap_text(tv, apply, shift_px, direction, run, animate=True, vertical=False):
    key = id(tv)
    g = _gen[key] = _gen.get(key, 0) + 1
    with tolerated():
        tv.animate().cancel()
    base = None
    with tolerated():
        base = _rest_color(tv, key)
    ok = False
    if animate and base is not None:
        with tolerated():
            ok = int(tv.getVisibility()) == 0 and int(tv.getWidth()) > 0
    if not ok:
        apply()
        if base is not None:
            _settle(tv, key, base)
        else:
            with tolerated():
                tv.setAlpha(1.0)
                tv.setTranslationX(0.0)
        return
    d = 1.0 if direction >= 0 else -1.0
    shift_px = int(round(shift_px))

    def back():
        if _gen.get(key) != g:
            return
        apply()
        with tolerated():
            tv.setTextColor(_signed(base & 0x00FFFFFF))
            (tv.setTranslationY if vertical else tv.setTranslationX)(float(d * shift_px))
            if vertical:
                tv.setAlpha(0.0)
            _slide(tv, vertical, 0.0, IN_MS, _interp(), 1.0 if vertical else None).start()
            _fade(tv, key, base, IN_MS, _interp())

    try:
        _slide(tv, vertical, -d * shift_px, OUT_MS, None, 0.0 if vertical else None).withEndAction(run(back)).start()
        _fade(tv, key, base & 0x00FFFFFF, OUT_MS)
    except Exception:
        apply()
        _settle(tv, key, base)


def pop_in(v):
    with tolerated():
        v.animate().cancel()
        v.setAlpha(0.0)
        v.setScaleX(0.86)
        v.setScaleY(0.86)
        v.animate().alpha(1.0).scaleX(1.0).scaleY(1.0).setDuration(POP_MS).setInterpolator(_interp()).start()


def cross(outs, ins, apply, shift_px, run, direction=1):
    g = _gen["cross"] = _gen.get("cross", 0) + 1
    d = 1.0 if direction >= 0 else -1.0
    sh = int(round(shift_px))
    live = []
    for v in list(outs) + list(ins):
        with tolerated():
            v.animate().cancel()
    for v in outs:
        with tolerated():
            if int(v.getVisibility()) == 0 and int(v.getWidth()) > 0:
                live.append(v)

    def rest(vs):
        for v in vs:
            with tolerated():
                v.setAlpha(1.0)
                v.setTranslationY(0.0)

    def back():
        if _gen.get("cross") != g:
            return
        apply()
        rest(outs)
        for v in ins:
            with tolerated():
                v.setAlpha(0.0)
                v.setTranslationY(float(d * sh))
                _slide(v, True, 0.0, IN_MS, _interp(), 1.0).start()

    if not live:
        back()
        return
    try:
        for i, v in enumerate(live):
            a = _slide(v, True, -d * sh, OUT_MS, None, 0.0)
            if i == 0:
                a = a.withEndAction(run(back))
            a.start()
    except Exception:
        apply()
        rest(outs)
        rest(ins)
