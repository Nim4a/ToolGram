"""Plays the animated cover on the fullscreen player (muted, looping), in the cover or behind the page."""
import threading
import time
import traceback

from elyx import strings

from .. import motion as _motion
from .. import coverart as _cover
from ..android import _cls, _layoutchg_proxy
from ..compat import dynamic_proxy, jarray, jint, run_on_ui_thread
from ..safe import tolerated

_MODES = ("off", "on")
_VLOOKS = {}  # track key -> (backdrop, palette) from the video, when it differs a lot from the still cover


def _motion_note(title):
    """A failed or missing animated cover is not a plugin crash: breadcrumb only."""
    with tolerated():
        from .. import crashlog
        crashlog.crumb("motion art: " + title)


def _keep_surface_listener():
    """Keeps the video surface alive while its view is moved to another container."""
    class _Keep(dynamic_proxy(_cls("android.view.TextureView$SurfaceTextureListener"))):
        def onSurfaceTextureAvailable(self, tex, w, h):
            pass

        def onSurfaceTextureSizeChanged(self, tex, w, h):
            pass

        def onSurfaceTextureDestroyed(self, tex):
            return False

        def onSurfaceTextureUpdated(self, tex):
            pass
    return _Keep()


class _QueueEditorMotionArt:
    def _motion_reattach(self, st):
        mv = st.get("mv")
        if mv and mv.get("tex") is not None and not mv["tv"].isAvailable():
            mv["tv"].setSurfaceTexture(mv["tex"])

    def _motion_mode(self):
        m = self.p.get_setting("motion_art", "off")
        return "off" if m in ("off", False, None, "") else "on"  # the old cover / full modes count as on

    def _motion_on(self):
        return self._motion_mode() != "off"

    def _motion_toggle(self):
        self._motion_set("off" if self._motion_on() else "on")

    _motion_menu = _motion_toggle

    def _motion_set(self, mode):
        self.p.set_setting("motion_art", mode)
        st = self._lyr_full
        if st:
            self._motion_drop(st)  # also retries the current song
            st["mv_say"] = mode != "off"
            st["look_key"] = None  # colours go back to the still cover's when turned off

    # ----- still frames: what stays on screen while the other crop loads -----
    def _motion_still_clear(self, st, keep=None):
        still = st.get("still")
        if still and (keep is None or still["key"] != keep):
            st.pop("still")
            with tolerated():
                still["view"].getParent().removeView(still["view"])

    def _motion_under_clear(self, st):
        under = st.pop("under", None)
        if under:
            with tolerated():
                under["box"].getParent().removeView(under["box"])

    def _motion_freeze(self, st):
        """Keeps the square video's current frame in the cover. Call while its view is still laid out."""
        mv = st.get("mv")
        if not mv or mv["full"] or mv.get("mp") is None or time.monotonic() - mv.get("t0", 1e18) < 0.4:
            return
        with tolerated():
            tv = mv["tv"]
            vw, vh = int(mv["mp"].getVideoWidth()), int(mv["mp"].getVideoHeight())
            if not tv.isAvailable() or vw <= 0 or vh <= 0:
                return
            n = min(720, vw)
            bmp = tv.getBitmap(n, max(1, n * vh // vw))
            iv = _cls("android.widget.ImageView")(self.act)
            iv.setScaleType(_cls("android.widget.ImageView$ScaleType").CENTER_CROP)
            iv.setImageBitmap(bmp)
            self._motion_still_clear(st)
            st["art_box"].addView(iv, int(st["art_box"].indexOfChild(mv["box"])),
                                  _cls("android.widget.FrameLayout$LayoutParams")(-1, -1))
            st["still"] = {"key": st["mv_want"][0], "view": iv, "bmp": bmp}

    def _motion_full_box(self, st, still=None):
        """The layer behind the lyrics: [still frame,] shade, extra darkening."""
        FL = _cls("android.widget.FrameLayout")
        FLP = _cls("android.widget.FrameLayout$LayoutParams")
        View = _cls("android.view.View")
        box = FL(self.act)
        if still is not None:
            iv = _cls("android.widget.ImageView")(self.act)
            iv.setScaleType(_cls("android.widget.ImageView$ScaleType").CENTER_CROP)
            iv.setImageBitmap(still)
            box.addView(iv, FLP(-1, -1))
        GD = _cls("android.graphics.drawable.GradientDrawable")
        ori = _cls("android.graphics.drawable.GradientDrawable$Orientation").TOP_BOTTOM
        shade = View(self.act)
        shade.setBackground(GD(ori, jarray(jint)([
            self._lyr_argb(c) for c in (0x73000000, 0x00000000, 0x33000000, 0xE6000000)])))
        box.addView(shade, FLP(-1, -1))
        dim = View(self.act)
        dim.setBackgroundColor(self._lyr_argb(0x99000000))
        dim.setAlpha(0.0)
        box.addView(dim, FLP(-1, -1))
        st["root"].addView(box, int(st["root"].indexOfChild(st["glit"])), FLP(-1, -1))
        return box, shade, dim

    # ----- colours from the video -----
    def _motion_colors(self, st, mv):
        key = st["mv_want"][0]
        if mv.get("colored") or time.monotonic() < mv.get("intro", 1e18):
            return
        if key in _VLOOKS:
            mv["colored"] = True
            return
        art = st.get("art_copy")
        if art is None or st.get("art_key") != key:
            return
        frame = mv["tv"].getBitmap(20, 20)
        px, ref = _cover.sample(frame), _cover.sample(art)
        if not px or not ref or sum(map(sum, px)) < len(px) * 36:  # a fade from black: look again later
            return
        mv["colored"] = True
        mean = lambda p: [sum(c[i] for c in p) / len(p) for i in range(3)]
        gap = sum((a - b) ** 2 for a, b in zip(mean(px), mean(ref))) ** 0.5
        a, b = _cover.palette(px)["acc"], _cover.palette(ref)["acc"]
        accent = sum((((a >> s) & 255) - ((b >> s) & 255)) ** 2 for s in (16, 8, 0)) ** 0.5
        if gap < 55 and accent < 100:
            return

        def work():
            res = _cover.render_px(px)

            def finish():
                if res is None:
                    return
                while len(_VLOOKS) >= 14:
                    _VLOOKS.pop(next(iter(_VLOOKS)))
                _VLOOKS[key] = res
                if self._lyr_full is st and st.get("key") == key:
                    self._lyr_full_show_look(st, key, res)
            run_on_ui_thread(finish)

        threading.Thread(target=work, daemon=True).start()

    def _motion_drop(self, st):
        self._motion_release(st)
        self._motion_still_clear(st)
        self._motion_under_clear(st)

    def _motion_release(self, st):
        mv = st.pop("mv", None)
        want = st.pop("mv_want", None)
        if not mv:
            return
        if want and mv.get("mp") is not None:
            with tolerated():  # the other page's video carries on from here
                st["mv_pos"] = (want[0], int(mv["mp"].getCurrentPosition()), time.monotonic(),
                                bool(mv["mp"].isPlaying()))
        with tolerated():
            mv["mp"].release()
        with tolerated():
            mv["surface"].release()
        with tolerated():
            mv["box"].getParent().removeView(mv["box"])
        with tolerated():
            mv["tex"].release()  # ours to release, since the listener keeps it
        if mv["full"]:
            with tolerated():
                st["art_box"].setAlpha(1.0)

    def _motion_tick(self, st):
        try:
            self._motion_tick_inner(st)
        except Exception:  # the caller swallows errors silently, so note it here
            _motion_note("tick crashed: " + traceback.format_exc()[-300:])

    def _motion_tick_inner(self, st):
        mc, pm = self._mini_playing()
        if not self._motion_on() or pm is None:
            self._motion_drop(st)
            return
        # on the player page the animation fills the artwork; on the lyrics page it plays behind the lyrics
        full = st["page"] == "lyrics" and st["h"] > st["w"]
        want = (self._key(pm), full)
        if want != st.get("mv_want"):
            old = st.get("mv_want")
            if old is None or old[0] != want[0]:
                self._motion_still_clear(st)
            self._motion_release(st)
            self._motion_under_clear(st)
            st["mv_want"] = want
            still = st.get("still")
            # the square frame only covers a real wait: a video already on disk needs no placeholder
            if full and still and not _motion.ready(self._motion_folder(), self._author_of(pm), self._title_of(pm)):
                box, _shade, dim = self._motion_full_box(st, still["bmp"])
                box.setAlpha(0.0)
                box.animate().alpha(1.0).setDuration(320).start()
                dim.animate().alpha(1.0).setDuration(320).start()
                st["under"] = {"box": box, "dim": dim}
            self._motion_load(st, want, self._author_of(pm), self._title_of(pm))
            return
        mv = st.get("mv")
        if not mv:
            return
        tv = mv["tv"]
        if not tv.isAvailable():  # the surface goes away when the app is in the background
            if mv.get("mp") is not None:
                with tolerated():
                    mv["mp"].release()
                mv["mp"] = None
            return
        if mv.get("mp") is None:
            self._motion_start(st, mv)
            return
        run = not mc.isMessagePaused()
        if run != bool(mv["mp"].isPlaying()):
            mv["mp"].start() if run else mv["mp"].pause()
        w, h = int(tv.getWidth()), int(tv.getHeight())
        if (w, h) != mv.get("size"):
            self._motion_fit(mv)
        with tolerated():
            self._motion_colors(st, mv)
        if not mv["full"] and time.monotonic() > mv.get("intro", 1e18):
            self._motion_still_clear(st)  # the video covers it now
        if mv["full"] and not st.get("swipe_busy") and time.monotonic() > mv.get("intro", 0.0):  # only touch the alphas when they differ: a write forces a redraw
            if float(st["art_box"].getAlpha()) != 1.0:
                st["art_box"].setAlpha(1.0)
            if float(mv["dim"].getAlpha()) != 1.0:
                mv["dim"].setAlpha(1.0)  # extra darkening keeps the lyrics readable

    def _motion_resume(self, st, mp):
        """Cover and lyrics pages use different crops (separate files): keep them on one timeline."""
        key, pos, at, playing = st.get("mv_pos") or (None, 0, 0.0, False)
        if key is None or key != st["mv_want"][0]:
            return
        with tolerated():
            dur = int(mp.getDuration())
            if dur > 0:
                if playing:
                    pos += int((time.monotonic() - at) * 1000)
                try:
                    mp.seekTo(pos % dur, 3)  # SEEK_CLOSEST (Android 8+)
                except Exception:
                    mp.seekTo(pos % dur)

    def _motion_fit(self, mv):
        """Centre-crop the video into its box. Needs the video size, so it runs right after prepare()."""
        if not mv or mv.get("mp") is None:
            return
        tv = mv["tv"]
        w, h = int(tv.getWidth()), int(tv.getHeight())
        if w <= 0 or h <= 0:
            return
        mv["size"] = (w, h)
        vw, vh = float(mv["mp"].getVideoWidth()), float(mv["mp"].getVideoHeight())
        if vw > 0 and vh > 0:
            k = max(w / vw, h / vh)
            m = _cls("android.graphics.Matrix")()
            m.setScale(float(vw * k / w), float(vh * k / h), w / 2.0, h / 2.0)
            tv.setTransform(m)

    def _motion_folder(self):
        return str(self.act.getCacheDir().getAbsolutePath()) + "/musicplus_motion"

    def _motion_load(self, st, want, artist, title):
        folder = self._motion_folder()

        def work():
            path, tall, why, tb = None, want[1], None, ""
            _motion.reset()
            try:
                path = _motion.fetch(folder, artist, title, tall)
                if path is None and tall:  # no 3:4 version: play the square one in the cover
                    _motion.log("no tall version, trying square")
                    path, tall = _motion.fetch(folder, artist, title, False), False
            except Exception as e:
                why = str(e)[:140]
                tb = traceback.format_exc()
                _motion.log("EXCEPTION " + tb[-600:])

            def show():
                try:
                    if self._lyr_full is not st or st.get("mv_want") != want:
                        _motion.log("result dropped: the song or page changed during the lookup")
                        return
                    say = st.pop("mv_say", False)
                    if path and not st.get("mv"):
                        # a square-only song still fills the lyrics page (centre-cropped), instead of
                        # playing as a small 1:1 box with the dark backdrop around it
                        self._motion_show(st, path, want[1])
                    elif not path:
                        _motion_note(why or "not found")
                        if say:  # the person just turned it on: a small notice, nothing more
                            self.p._bulletin(strings("motion_none"))
                except Exception:
                    _motion_note("could not show the result: " + traceback.format_exc()[-300:])
            self.handler.post(self.Run(show))

        threading.Thread(target=work, daemon=True).start()

    def _motion_show(self, st, path, full):
        FL = _cls("android.widget.FrameLayout")
        FLP = _cls("android.widget.FrameLayout$LayoutParams")
        tv = _cls("android.view.TextureView")(self.act)
        with tolerated():
            tv.setOpaque(True)  # the video fills its box: no blending pass needed
        tv.setAlpha(0.0)
        with tolerated():
            tv.setSurfaceTextureListener(_keep_surface_listener())
        with tolerated():  # refit the moment rotation resizes it, so it never shows stretched
            tv.addOnLayoutChangeListener(_layoutchg_proxy()(lambda: self._motion_fit(st.get("mv"))))
        dim, placeholder = None, False
        if full:
            under = st.pop("under", None)
            if under:
                box, dim, placeholder = under["box"], under["dim"], True
                box.addView(tv, 1, FLP(-1, -1))  # above the still, below the shading
            else:
                box, shade, dim = self._motion_full_box(st)
                box.addView(tv, 0, FLP(-1, -1))
        else:
            box = FL(self.act)
            box.addView(tv, FLP(-1, -1))
            st["art_box"].addView(box, FLP(-1, -1))
        st["mv"] = {"box": box, "tv": tv, "dim": dim, "path": path, "full": full, "mp": None, "placeholder": placeholder}

    def _motion_start(self, st, mv):
        try:
            mp = _cls("android.media.MediaPlayer")()
            mv["mp"] = mp
            mv["tex"] = mv["tv"].getSurfaceTexture()
            mv["surface"] = _cls("android.view.Surface")(mv["tex"])
            mp.setDataSource(mv["path"])
            mp.setSurface(mv["surface"])
            mp.setVolume(0.0, 0.0)
            mp.setLooping(True)
            mp.prepare()
            self._motion_resume(st, mp)
            mp.start()
            mv.pop("size", None)
            self._motion_fit(mv)  # sized before the first visible frame: it used to show stretched for a moment
            tv = mv["tv"]
            ease = _cls("android.view.animation.DecelerateInterpolator")(1.6)
            mv["t0"] = time.monotonic()
            mv["intro"] = mv["t0"] + 0.9
            if mv["full"] and mv.get("placeholder"):  # over the still: a plain cross-fade, no zoom
                tv.animate().alpha(1.0).setStartDelay(120).setDuration(520).setInterpolator(ease).start()
                mv["dim"].animate().alpha(1.0).setStartDelay(0).setDuration(320).start()
            elif mv["full"]:  # behind the lyrics: settles in from slightly zoomed while the darkening fades in
                tv.setScaleX(1.08)
                tv.setScaleY(1.08)
                tv.animate().alpha(1.0).scaleX(1.0).scaleY(1.0).setStartDelay(160).setDuration(700).setInterpolator(ease).start()
                if mv.get("dim") is not None:
                    mv["dim"].animate().alpha(1.0).setStartDelay(160).setDuration(700).start()
                mv["intro"] = time.monotonic() + 1.1
            else:
                tv.animate().alpha(1.0).setStartDelay(160).setDuration(520).setInterpolator(ease).start()
        except Exception as e:
            _motion_note("playback failed %s: %s" % (type(e).__name__, str(e)[:160]))
            want = st.get("mv_want")
            self._motion_drop(st)
            st["mv_want"] = want  # do not retry a file this phone cannot play
