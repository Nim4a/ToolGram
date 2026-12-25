"""Small crisp icons drawn once with Canvas, so they never depend on Telegram's drawable names.

Every icon is painted white on a transparent bitmap and tinted by the ImageView colour filter.
"""
from .compat import jclass, jfloat, jint
from .safe import tolerated

_CACHE = {}
_GRID = 24.0


def _f(v):
    return jfloat(float(v)) if jfloat is not None else float(v)


def _line(p, *pts):
    p.moveTo(_f(pts[0][0]), _f(pts[0][1]))
    for x, y in pts[1:]:
        p.lineTo(_f(x), _f(y))


def _draw(name, cv, paint, Path, Style, RectF):
    def stroke(w):
        paint.setStyle(Style.STROKE)
        paint.setStrokeWidth(_f(w))

    def fill(w=0.0):
        if w:
            paint.setStyle(Style.FILL_AND_STROKE)
            paint.setStrokeWidth(_f(w))
        else:
            paint.setStyle(Style.FILL)

    p = Path()
    if name == "expand":
        stroke(2.1)
        for pts in (((4, 9), (4, 4), (9, 4)), ((15, 4), (20, 4), (20, 9)),
                    ((20, 15), (20, 20), (15, 20)), ((9, 20), (4, 20), (4, 15))):
            _line(p, *pts)
    elif name == "collapse":
        stroke(2.1)
        for pts in (((4, 9), (9, 9), (9, 4)), ((15, 4), (15, 9), (20, 9)),
                    ((20, 15), (15, 15), (15, 20)), ((9, 20), (9, 15), (4, 15))):
            _line(p, *pts)
    elif name == "close":
        stroke(2.2)
        _line(p, (6, 6), (18, 18))
        _line(p, (18, 6), (6, 18))
    elif name == "play":
        fill(2.0)
        _line(p, (8, 5.5), (18.5, 12), (8, 18.5))
        p.close()
    elif name == "pause":
        fill()
        for x0 in (6.2, 13.8):
            p.addRoundRect(RectF(_f(x0), _f(5.0), _f(x0 + 4.0), _f(19.0)), _f(1.4), _f(1.4),
                           jclass("android.graphics.Path$Direction").CW)
    elif name in ("next", "prev"):
        fill(1.8)
        sx = 1.0 if name == "next" else -1.0
        cx = 0.0 if name == "next" else 24.0
        _line(p, (cx + sx * 5.5, 6.0), (cx + sx * 15.0, 12.0), (cx + sx * 5.5, 18.0))
        p.close()
        x0, x1 = sorted((cx + sx * 16.4, cx + sx * 19.0))
        p.addRoundRect(RectF(_f(x0), _f(5.6), _f(x1), _f(18.4)), _f(1.2), _f(1.2),
                       jclass("android.graphics.Path$Direction").CW)
    elif name == "sparkle":
        fill()
        p.moveTo(_f(11), _f(3))
        for x, y in ((11.9, 9.1), (18, 10), (11.9, 10.9), (11, 17), (10.1, 10.9), (4, 10), (10.1, 9.1)):
            p.lineTo(_f(x), _f(y))
        p.close()
        q = Path()
        q.moveTo(_f(18.5), _f(14.5))
        for x, y in ((19.1, 17.4), (22, 18), (19.1, 18.6), (18.5, 21.5), (17.9, 18.6), (15, 18), (17.9, 17.4)):
            q.lineTo(_f(x), _f(y))
        q.close()
        cv.drawPath(q, paint)
    elif name == "more":
        fill()
        for y in (5.5, 12.0, 18.5):
            cv.drawCircle(_f(12), _f(y), _f(1.9), paint)
        return
    elif name == "dot":
        fill()
        cv.drawCircle(_f(12), _f(12), _f(11), paint)
        return
    elif name == "glint":
        fill()
        p.moveTo(_f(12), _f(0.5))
        for cx, cy, x, y in ((12.5, 11.5, 23.5, 12), (12.5, 12.5, 12, 23.5), (11.5, 12.5, 0.5, 12), (11.5, 11.5, 12, 0.5)):
            p.quadTo(_f(cx), _f(cy), _f(x), _f(y))
        p.close()
        cv.drawPath(p, paint)
        cv.drawCircle(_f(12), _f(12), _f(2.4), paint)
        return
    elif name == "queue":
        stroke(2.1)
        for y, x1 in ((7.0, 20.0), (12.0, 20.0), (17.0, 14.0)):
            _line(p, (9.0, y), (x1, y))
        cv.drawPath(p, paint)
        fill()
        for y in (7.0, 12.0, 17.0):
            cv.drawCircle(_f(4.6), _f(y), _f(1.5), paint)
        return
    elif name == "lyrics":
        stroke(2.0)
        p.addRoundRect(RectF(_f(3), _f(4), _f(21), _f(17)), _f(3.5), _f(3.5),
                       jclass("android.graphics.Path$Direction").CW)
        _line(p, (8, 17), (8, 21), (12.5, 17))
        _line(p, (7.5, 9.2), (16.5, 9.2))
        _line(p, (7.5, 12.6), (13, 12.6))
    elif name == "pitch":  # a music note
        fill()
        cv.drawCircle(_f(8.5), _f(17.5), _f(3.5), paint)
        stroke(2.0)
        _line(p, (11.0, 17.5), (11.0, 4.5), (18.0, 7.0))
    elif name == "speed":  # a gauge: arc, needle and hub
        stroke(2.0)
        p.arcTo(RectF(_f(3), _f(5), _f(21), _f(23)), _f(180), _f(180))
        _line(p, (12.0, 14.0), (16.6, 9.0))
        cv.drawPath(p, paint)
        fill()
        cv.drawCircle(_f(12), _f(14), _f(1.9), paint)
        return
    elif name == "lyrics":  # three lines of text
        stroke(2.0)
        _line(p, (5.0, 7.0), (19.0, 7.0))
        _line(p, (5.0, 12.0), (19.0, 12.0))
        _line(p, (5.0, 17.0), (13.0, 17.0))
        cv.drawPath(p, paint)
        return
    elif name == "eq":
        stroke(2.0)
        for x in (6.0, 12.0, 18.0):
            _line(p, (x, 4.0), (x, 20.0))
        cv.drawPath(p, paint)
        fill()
        for x, y in ((6.0, 15.0), (12.0, 8.0), (18.0, 13.0)):
            cv.drawCircle(_f(x), _f(y), _f(2.6), paint)
        return
    elif name == "settings":  # three horizontal sliders with knobs
        stroke(2.0)
        for y in (6.0, 12.0, 18.0):
            _line(p, (4.0, y), (20.0, y))
        cv.drawPath(p, paint)
        fill()
        for x, y in ((15.0, 6.0), (8.5, 12.0), (14.0, 18.0)):
            cv.drawCircle(_f(x), _f(y), _f(2.6), paint)
        return
    elif name == "rotate":  # a circular arrow
        stroke(2.0)
        p.addArc(RectF(_f(5), _f(5), _f(19), _f(19)), _f(-60), _f(280))
        cv.drawPath(p, paint)
        fill()
        tri = Path()
        _line(tri, (8.7, 5.0), (8.6, 9.2), (4.6, 5.8))
        tri.close()
        cv.drawPath(tri, paint)
        return
    elif name == "cover":  # a framed picture with a play triangle
        stroke(2.0)
        p.addRoundRect(RectF(_f(4), _f(4), _f(20), _f(20)), _f(4.5), _f(4.5),
                       jclass("android.graphics.Path$Direction").CW)
        cv.drawPath(p, paint)
        fill()
        tri = Path()
        _line(tri, (10, 8.5), (10, 15.5), (15.5, 12))
        tri.close()
        cv.drawPath(tri, paint)
        return
    elif name == "text":
        fill()
        paint.setTextSize(_f(15))
        paint.setFakeBoldText(True)
        cv.drawText("Aa", _f(3.0), _f(17.5), paint)
        return
    cv.drawPath(p, paint)


def bitmap(name, size=96):
    key = (name, size)
    b = _CACHE.get(key)
    if b is not None:
        return b
    Bitmap = jclass("android.graphics.Bitmap")
    bmp = Bitmap.createBitmap(size, size, jclass("android.graphics.Bitmap$Config").ARGB_8888)
    cv = jclass("android.graphics.Canvas")(bmp)
    paint = jclass("android.graphics.Paint")(1)
    paint.setColor(jint(-1))  # jint: a bare Python int picks Paint.setColor(long) -> "Invalid id 63"
    with tolerated():
        paint.setStrokeCap(jclass("android.graphics.Paint$Cap").ROUND)
        paint.setStrokeJoin(jclass("android.graphics.Paint$Join").ROUND)
    s = size / _GRID
    cv.scale(_f(s), _f(s))
    _draw(name, cv, paint, jclass("android.graphics.Path"), jclass("android.graphics.Paint$Style"),
          jclass("android.graphics.RectF"))
    _CACHE[key] = bmp
    return bmp


def view(own, name, tint, pad=10, size=96):
    """ImageView showing the icon; `pad` in dp. Returns the view."""
    iv = jclass("android.widget.ImageView")(own.act)
    iv.setImageBitmap(bitmap(name, size))
    iv.setColorFilter(tint)
    iv.setPadding(own.dp(pad), own.dp(pad), own.dp(pad), own.dp(pad))
    return iv


def set_icon(iv, name, size=96):
    with tolerated():
        iv.setImageBitmap(bitmap(name, size))
