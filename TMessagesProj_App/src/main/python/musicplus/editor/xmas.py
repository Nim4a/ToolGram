import random
import time

from .. import perfmon
from ..android import _cls
from ..compat import jarray, jfloat
from ..helpers import _argb
from ..safe import tolerated

_START_DELAY = 1.4  # seconds the sheet must have been visible before snow starts (and after each resume)

# (flakes, sizes dp, alpha range, seconds per screen-height fall, sway dp, sway period ms)
_LAYERS = (
    (9, (3, 3, 4), (110, 170), 26.0, 10, 5200),   # far: small, dim, slow
    (9, (4, 4, 5), (150, 205), 18.0, 14, 4100),   # mid
    (8, (5, 6, 6), (185, 235), 13.0, 18, 3300),   # near: bigger, brighter, fast
)


class _QueueEditorXmas:
    """Christmas decor over the sheet: falling snow only.

    Cost model: the snow is 3 parallax layers (one view each, holding that layer's flakes twice so the
    fall loops seamlessly), so only 6 native property animators run in total and nothing is driven
    from Python per frame. The glass effect re-renders on every drawn frame, so the snow only runs
    while it can actually be seen:
      * not before the queue loading overlay is gone,
      * not while the sheet is closed / minimised away, or the tab / app is not visible,
      * not when the system has animations turned off or power saving is on.
    `_xmas_sync()` is the single place that decides; it is cheap and is called from the sheet's
    regular tick, so a stopped or cancelled animation also heals itself.
    Animators are cancelled and rebuilt rather than paused/resumed, so there is no stale state."""

    _xmas_anims = ()
    _xmas_live = False
    _xmas_w = 0
    _xmas_tok = 0
    _xmas_wtok = 0
    _xmas_vis_t = 0.0
    _xmas_y = ()
    _xmas_t0 = 0.0
    _xmas_intro_s = 0.0
    _xmas_scrolling = False
    _xmas_scroll_t = 0.0
    xmas_layer = None

    def _build_xmas(self, stage):
        self._xmas_anims = []
        self._xmas_live = False
        self._xmas_w = 0
        self.xmas_layer = None
        with tolerated():
            try:
                if not bool(self.p.get_setting("holiday_effects", True)):
                    return
            except Exception:
                pass
            FL = _cls("android.widget.FrameLayout")
            FLP = _cls("android.widget.FrameLayout$LayoutParams")
            layer = FL(self.act)
            layer.setClickable(False)
            layer.setFocusable(False)
            with tolerated():
                layer.setImportantForAccessibility(4)
            layer.setVisibility(8)
            with tolerated():
                layer.setTag("xmas")  # the glass overlap logic skips it, so snow stays between tab row and mini player
            stage.addView(layer, FLP(-1, -1))
            self.xmas_layer = layer
            self._xmas_groups = []
            self._xmas_kick()

    # ---------- state ----------
    def _xmas_to_front(self):
        """Keep the snow above the loading spinner overlay (added to the stage later)."""
        with tolerated():
            if self.xmas_layer is not None:
                self.xmas_layer.bringToFront()

    def _xmas_ready(self):
        layer = self.xmas_layer
        if layer is None:
            self._xmas_vis_t = 0.0
            return False
        seen = False
        try:
            seen = (not getattr(self, "_closing", False) and bool(self.dialog.isShowing())
                    and self.stage is not None and bool(self.stage.isShown())
                    and int(self.stage.getWindowVisibility()) == 0 and int(self.stage.getWidth()) > 0)
        except Exception:
            seen = False
        if not seen:
            self._xmas_vis_t = 0.0
            return False
        with tolerated():
            if not self.p._snow_on():  # follows Telegram's own snow when the setting is Auto
                return False
        now = time.monotonic()
        if not self._xmas_vis_t:
            self._xmas_vis_t = now
        if now - self._xmas_vis_t < _START_DELAY:
            return False
        with tolerated():
            if not bool(_cls("android.animation.ValueAnimator").areAnimatorsEnabled()):
                return False
        with tolerated():
            pm = self.act.getSystemService("power")
            if pm is not None and bool(pm.isPowerSaveMode()):
                return False
        return True

    def _xmas_alive(self):
        an = self._xmas_anims
        if not self._xmas_live or not an:
            return False
        try:
            return all(bool(a.isStarted()) and not bool(a.isPaused()) for a in an)
        except Exception:
            return False

    def _xmas_sync(self):
        """Start / stop the snow to match what is on screen. Safe to call often."""
        if self.xmas_layer is None:
            return
        try:
            want = self._xmas_ready()
        except Exception:
            want = False
        if not want:
            if self._xmas_live or self._xmas_anims:
                self._xmas_stop()
            return
        with tolerated():
            w = int(self.stage.getWidth())
            if abs(w - self._xmas_w) > self.dp(30):
                self._xmas_halt()
                self._xmas_rebuild(w)
        if not self._xmas_alive():
            try:
                self._xmas_start()
            except Exception as e:
                with tolerated():
                    self.p._pp_log("xmas start failed: %r" % (e,))
        elif not self._xmas_scrolling:
            with tolerated():
                if float(self.xmas_layer.getAlpha()) < 0.99 and self.xmas_layer.animate() is not None:
                    self.xmas_layer.setAlpha(1.0)

    def _xmas_kick(self):
        """(Re)start the light visibility watcher. It is faster than the sheet tick (which idles at 2s), so
        the snow starts right after the loading overlay goes and stops as soon as the sheet is hidden."""
        self._xmas_wtok = getattr(self, "_xmas_wtok", 0) + 1
        tok = self._xmas_wtok
        miss = [0]

        def watch():
            if tok != self._xmas_wtok or self.xmas_layer is None:
                return
            self._xmas_sync()
            if self._xmas_live:
                miss[0] = 0
            else:
                miss[0] += 1
            try:
                gone = not bool(self.dialog.isShowing())
            except Exception:
                gone = True
            if gone and miss[0] > 40:  # sheet closed for ~15s: stop polling, reopen() re-kicks
                return
            idle = False
            with tolerated():
                idle = not self._xmas_live and not self.p._snow_on()
            self.handler.postDelayed(self.Run(watch), 3000 if idle else 450)  # relax while Telegram shows no snow

        self.handler.postDelayed(self.Run(watch), 200)

    def _xmas_scrolled(self):
        """Called by the glass when a page scrolls. Frames are heavy while scrolling, which makes falling
        flakes look like they change speed, so the snow fades out while scrolling and back in after."""
        layer = self.xmas_layer
        if layer is None or not self._xmas_live:
            return
        self._xmas_scroll_t = time.monotonic()
        if self._xmas_scrolling:
            return
        self._xmas_scrolling = True
        with tolerated():
            layer.animate().cancel()
            layer.animate().alpha(0.0).setDuration(120).start()
        def settle():
            if not self._xmas_scrolling:
                return
            if time.monotonic() - self._xmas_scroll_t < 0.35:
                self.handler.postDelayed(self.Run(settle), 150)
                return
            self._xmas_scrolling = False
            with tolerated():
                layer.animate().cancel()
                layer.animate().alpha(1.0).setDuration(450).start()

        self.handler.postDelayed(self.Run(settle), 400)

    def _xmas_set_glass(self, on):
        with tolerated():
            g = getattr(self, "_glass", None)
            if g is not None:
                g.snowing = bool(on)
                g.on_scroll = self._xmas_scrolled if on else None

    # ---------- build (flake layers) ----------
    def _xmas_rebuild(self, W):
        FL = _cls("android.widget.FrameLayout")
        FLP = _cls("android.widget.FrameLayout$LayoutParams")
        View = _cls("android.view.View")
        GD = _cls("android.graphics.drawable.GradientDrawable")
        dp = self.dp
        layer = self.xmas_layer
        layer.removeAllViews()
        self._xmas_groups = []
        P = max(dp(320), int(self.screen_h))  # one fall period: at least the tallest the stage can get
        rnd = random.Random(1225)
        bg = int(self.c_bg)
        lum = (((bg >> 16) & 255) * 299 + ((bg >> 8) & 255) * 587 + (bg & 255) * 114) / 1000.0
        rgb = (150, 176, 210) if lum > 150 else (255, 255, 255)
        for n, sizes, (a0, a1), secs, sway_dp, sway_ms in _LAYERS:
            sway = dp(sway_dp)
            grp = FL(self.act)
            grp.setClickable(False)
            lo, hi = sway, max(sway + 1, int(W) - sway)
            for i in range(n):
                s = dp(rnd.choice(sizes))
                x = int(lo + rnd.random() * max(1, hi - lo - s))
                y = int((i + 0.1 + rnd.random() * 0.8) / n * P)
                for yy in (y, y + P):  # second copy one period lower => seamless loop
                    v = View(self.act)
                    g = GD()
                    g.setShape(1)
                    g.setColor(_argb(rnd.randint(a0, a1), *rgb))
                    v.setBackground(g)
                    lp = FLP(s, s, 51)
                    lp.setMargins(x, yy, 0, 0)
                    grp.addView(v, lp)
            layer.addView(grp, FLP(int(W), 2 * P, 51))
            self._xmas_groups.append((grp, P, int(secs * 1000 * (0.9 + rnd.random() * 0.2)), sway, sway_ms))
        self._xmas_w = int(W)

    # ---------- run ----------
    def _xmas_start(self):
        """Each group starts fully above the screen and falls in (no flakes popping up mid-screen). A short
        fast-then-easing intro fills the screen, then a steady one-period loop (started by its own start
        delay, so no callbacks are involved) takes over exactly where the intro ended."""
        self._xmas_halt()
        groups = getattr(self, "_xmas_groups", None)
        if not groups:
            return
        OA = _cls("android.animation.ObjectAnimator")
        Lin = _cls("android.view.animation.LinearInterpolator")
        try:
            ease = _cls("android.view.animation.PathInterpolator")(0.5, 0.75)  # 3x speed easing down to 1x
        except Exception:
            ease = Lin()
        self._xmas_scrolling = False
        with tolerated():
            self.xmas_layer.animate().cancel()
        self.xmas_layer.setAlpha(1.0)
        steady, intro = [], []

        def make(grp, prop, a, b, ms, repeat, mode, ip=None, delay=0):
            an = OA.ofFloat(grp, prop, jarray(jfloat)([float(a), float(b)]))
            an.setDuration(int(ms))
            an.setRepeatCount(repeat)
            an.setRepeatMode(mode)
            perfmon.track_anim(an, "xmas")
            if ip is not None:
                an.setInterpolator(ip)
            if delay:
                an.setStartDelay(int(delay))
            return an

        try:
            for grp, P, fall_ms, sway, sway_ms in groups:
                t_in = int(fall_ms * 0.5)
                grp.setTranslationY(float(-2 * P))
                a = make(grp, "translationY", -2 * P, -P, t_in, 0, 1, ease)
                b = make(grp, "translationY", -P, 0, fall_ms, -1, 1, Lin(), delay=t_in)
                c = make(grp, "translationX", -sway, sway, sway_ms, -1, 2)
                for an in (a, b, c):
                    an.start()
                with tolerated():
                    c.setCurrentPlayTime(int(random.random() * sway_ms))
                intro.append(a)
                steady += [b, c]
        except Exception:
            for an in intro + steady:
                with tolerated():
                    an.cancel()
            raise
        self._xmas_intro = intro
        self._xmas_anims = steady
        self._xmas_live = True
        self._xmas_t0 = time.monotonic()
        self.xmas_layer.setVisibility(0)
        self._xmas_set_glass(True)

    def _xmas_halt(self):
        for an in list(self._xmas_anims) + list(getattr(self, "_xmas_intro", ()) or ()):
            with tolerated():
                an.cancel()
        self._xmas_anims = []
        self._xmas_intro = []

    def _xmas_stop(self):
        self._xmas_halt()
        self._xmas_live = False
        self._xmas_scrolling = False
        with tolerated():
            if self.xmas_layer is not None:
                self.xmas_layer.animate().cancel()
                self.xmas_layer.setVisibility(8)
        self._xmas_set_glass(False)

    # kept for callers that still use the old names
    def _xmas_pause(self):
        self._xmas_stop()

    def _xmas_resume(self):
        self._xmas_sync()
