import colorsys
import math
import traceback
import random
import threading
import time
from collections import OrderedDict

from .. import perfmon
from ..compat import find_class, get_private_field, jarray, jclass, jfloat, jint, run_on_ui_thread
from ..compat import get_last_fragment
from elyx import assets, strings
from ..android import _anim_proxy, _cls, _dismiss_proxy, _key_proxy, _layoutchg_proxy, _mix, _proxy, _seek_proxy, _viewlong_proxy
from ..helpers import _fmt_time, mem_tight
from ..safe import tolerated
from .. import icons as _ic
from .. import lyrics_fx as _fx
from ..beat import Beat
from .. import coverart as _cover
from .. import crashlog
from ..helpers import _signed
from .. import lyrics_live as _live
from .motion_art import _VLOOKS


_TICK = 90  # ms between beat / layout updates
_LOOKS = OrderedDict()   # track key -> (blurred backdrop, palette): a song change reuses it instantly
_LOOK_MAX = 14
_HQS = OrderedDict()     # track key -> sharp cover bitmap (embedded art), a few neighbours
_HQ_MAX = 7  # playing + next + previous, with a little history
_SHOWN = OrderedDict()   # track key -> the cover as last shown on the page (any source), for an instant reopen
_SHOWN_MAX = 6


def _remember_art(key, bmp, rank=3):
    if key is None or bmp is None:
        return
    try:
        _SHOWN[key] = (bmp, rank)
        _SHOWN.move_to_end(key)
        while len(_SHOWN) > _SHOWN_MAX:
            _SHOWN.popitem(last=False)
    except Exception:
        pass
_busy_looks, _busy_hq = set(), set()
_HQ_NAT = OrderedDict()  # track key -> longest side of the embedded art (so small originals are not re-decoded)
_hq_wait = {}            # track key -> callbacks waiting on the decode in flight
_DOTS = 28  # background particle count
_PH = []  # the decoded placeholder artwork


def _f(v):
    return jfloat(v) if jfloat is not None else v


def _rgba(c, a):
    """Return colour c (RGB, any alpha) with alpha a (0-255) as an ARGB int."""
    return (int(a) << 24) | (int(c) & 0xFFFFFF)

_IMMERSIVE = 0x500  # stable layout drawn behind the status bar; status and navigation bars stay visible
_IMMERSIVE_HIDDEN = 0x1506  # the same, with both bars hidden (sticky: an edge swipe shows them briefly)
_SCALES = (1.0, 1.15, 1.3, 1.5, 1.7)


class _QueueEditorLyricsFull:
    """Fullscreen, distraction-free lyrics page.

    The live lyrics ScrollView is moved into an immersive dialog and put back on dismiss, so sync,
    scrolling, tap-to-seek, search and the chosen animation all keep working unchanged.

    Look: a gradient sky with slowly drifting aurora glows and beat-reactive glitter, lyrics that fade out
    at the top and bottom edge, a now-playing header (cover, title, artist) and a bottom player with
    a seek bar and prev / play / next. Landscape puts the player on the left and lyrics on the right.
    The menu button holds the page's options. The entry point is an icon button in the player's top bar; tapping the queue name at the top leaves the page again.
    """
    _lyr_full = None

    # lyric colours: the cover palette while the page is open, the player's own otherwise
    def _lyr_pal(self, key, normal):
        pal = (self.__dict__.get("_lyr_full") or {}).get("pal")
        return pal[key] if pal else getattr(self, normal)

    lyr_ct = property(lambda self: self._lyr_pal("text", "c_text"))
    lyr_cs = property(lambda self: self._lyr_pal("sub", "c_sub"))
    lyr_cbg = property(lambda self: self._lyr_pal("bg", "c_bg"))

    # ---------- entry icon (top-left of the player's top bar) ----------
    def _lyr_full_make_topbtn(self):
        iv = _ic.view(self, "expand", self.c_text, pad=12)
        iv.setContentDescription(strings("fullscreen_player"))
        iv.setOnClickListener(self.Click(lambda v: self._lyr_full_open()))
        self._lyr_full_press(iv)
        return iv

    def _lyr_full_press(self, v):
        def touch(vv, e):
            a = int(e.getActionMasked())
            with tolerated():
                self._lyr_full_poke()
            if a == 0:
                vv.animate().scaleX(0.88).scaleY(0.88).setDuration(90).start()
            elif a in (1, 3):
                vv.animate().scaleX(1.0).scaleY(1.0).setDuration(170).start()
            return False

        with tolerated():
            v.setOnTouchListener(self.Touch(touch))

    # ---------- small builders ----------
    def _lyr_full_glass(self, name, desc, fn, size=44, pad=11, tint=None):
        dp, A = self.dp, self._lyr_argb
        iv = _ic.view(self, name, self.c_text if tint is None else tint, pad=pad)
        bg = _cls("android.graphics.drawable.GradientDrawable")()
        bg.setShape(1)
        bg.setColor(A(0x24FFFFFF))
        bg.setStroke(dp(1), A(0x1FFFFFFF))
        iv.setBackground(bg)
        iv.setContentDescription(desc)
        iv.setOnClickListener(self.Click(lambda v: fn()))
        self._lyr_full_press(iv)
        return iv

    def _lyr_full_glass_search(self, desc, fn, size=44, pad=11):
        """A glass button with the search glyph (search in the lyrics text)."""
        dp, A = self.dp, self._lyr_argb
        iv = self._glyph_icon(("msg_search", "ic_ab_search", "msg2_search", "ic_search"), self.c_text, pad=pad)
        bg = _cls("android.graphics.drawable.GradientDrawable")()
        bg.setShape(1)
        bg.setColor(A(0x24FFFFFF))
        bg.setStroke(dp(1), A(0x1FFFFFFF))
        iv.setBackground(bg)
        iv.setContentDescription(desc)
        iv.setOnClickListener(self.Click(lambda v: fn()))
        self._lyr_full_press(iv)
        return iv

    def _lyr_full_like_refresh(self, st, pm=None):
        iv = st.get("like")
        if iv is None:
            return
        if pm is None:
            _, pm = self._mini_playing()
        liked = bool(pm is not None and self.p._is_track_liked(pm))
        pal = st.get("pal")
        tint = (pal["acc"] if liked else pal["sub"]) if pal else self.c_sub
        sig = (liked, tint)
        if st.get("_like_sig") == sig:
            return
        st["_like_sig"] = sig
        iv.setImageResource(self._like_ids[1 if liked else 0])
        iv.setColorFilter(self._lyr_argb(tint))
        iv.setContentDescription(strings("remove_from_liked_songs") if liked else strings("add_to_liked_songs"))

    def _lyr_full_like_tap(self):
        st = self._lyr_full
        if not st:
            return
        self._mini_toggle_like()
        st["_like_sig"] = None
        with tolerated():
            self._lyr_full_like_refresh(st)
            b = st["like"]
            b.animate().cancel()
            b.setScaleX(0.55)
            b.setScaleY(0.55)
            b.animate().scaleX(1.0).scaleY(1.0).setDuration(420).setInterpolator(
                _cls("android.view.animation.OvershootInterpolator")(4.0)).start()

    def _lyr_full_loop(self, st, v, prop, a, b, dur, mode=2):
        an = _cls("android.animation.ObjectAnimator").ofFloat(v, prop, jarray(jfloat)([_f(a), _f(b)]))
        an.setDuration(int(dur))
        an.setRepeatCount(-1)
        an.setRepeatMode(mode)
        an.setInterpolator(_cls("android.view.animation.AccelerateDecelerateInterpolator")())
        an.start()
        st["anims"].append(an)
        perfmon.track_anim(an, "fullscreen_backdrop")
        return an

    # ---------- cover backdrop + palette ----------
    def _lyr_full_backdrop(self, st, root):
        FLP = _cls("android.widget.FrameLayout$LayoutParams")
        img = _cls("android.widget.ImageView")(self.act)
        img.setScaleType(_cls("android.widget.ImageView$ScaleType").CENTER_CROP)
        root.addView(img, FLP(-1, -1))
        scrim = _cls("android.view.View")(self.act)
        scrim.setBackgroundColor(self._lyr_argb(0x33000000))
        root.addView(scrim, FLP(-1, -1))
        with tolerated():  # fine grain over the dark, heavily blurred gradient hides its colour banding
            grain = _cls("android.view.View")(self.act)
            grain.setBackground(self._lyr_grain_drawable())
            root.addView(grain, FLP(-1, -1))
        st["backdrop"] = img
        self._lyr_full_loop(st, img, "scaleX", 1.15, 1.5, 19000)
        self._lyr_full_loop(st, img, "scaleY", 1.15, 1.5, 19000)
        self._lyr_full_loop(st, img, "rotation", -5.0, 5.0, 31000)

    def _lyr_grain_drawable(self):
        """A tiled, pixel-for-pixel noise tile: random white/black specks of low alpha, so it adds
        grain without lifting or dimming the picture on average."""
        d = _QueueEditorLyricsFull.__dict__.get("_grain_tile")
        if d is None:
            n, amp = 128, 12
            rnd = random.Random(7)
            px = []
            for _ in range(n * n):
                v = rnd.random() + rnd.random() - 1.0  # triangular -1..1, mostly small
                a = int(abs(v) * amp)
                c = 0xFFFFFF if v > 0 else 0x000000
                c = (a << 24) | c
                px.append(c - 0x100000000 if c & 0x80000000 else c)
            B = _cls("android.graphics.Bitmap")
            bmp = B.createBitmap(n, n, _cls("android.graphics.Bitmap$Config").ARGB_8888)
            bmp.setPixels(jarray(jint)(px), 0, n, 0, 0, n, n)
            with tolerated():
                bmp.setDensity(int(self.act.getResources().getDisplayMetrics().densityDpi))
            d = bmp
            _QueueEditorLyricsFull._grain_tile = d
        draw = _cls("android.graphics.drawable.BitmapDrawable")(self.act.getResources(), d)
        TM = _cls("android.graphics.Shader$TileMode")
        draw.setTileModeXY(TM.REPEAT, TM.REPEAT)
        return draw

    def _lyr_full_default_pal(self):
        acc = int(self.c_accent) & 0xFFFFFF
        r, g, b = acc >> 16, (acc >> 8) & 255, acc & 255
        return _cover.palette([(r, g, b)] * 64)

    def _lyr_full_placeholder(self):
        """The note shown wherever a track has no picture (yet)."""
        try:
            if not _PH:
                data = assets["art_placeholder.png"].content_bytes()
                _PH.append(_cls("android.graphics.BitmapFactory").decodeByteArray(data, 0, len(data)))
            iv = _cls("android.widget.ImageView")(self.act)
            iv.setImageBitmap(_PH[0])
            iv.setColorFilter(self.c_sub)
            return iv
        except Exception:
            return self._glyph_icon(("files_music", "msg_filled_data_music"), self.c_sub, pad=12, size=24)

    def _lyr_full_ph_sync(self, st):
        """Placeholder visible exactly when the cover view has no picture."""
        with tolerated():
            st["glyph"].setVisibility(8 if self._lyr_full_bitmap_of(st["cover"]) is not None else 0)

    def _lyr_full_bitmap_of(self, view):
        """The bitmap a BackupImageView is showing (full image or thumbnail), or None."""
        with tolerated():
            rcv = view.getImageReceiver()
            for name in ("getBitmap", "getBitmapSafe"):
                with tolerated():
                    b = self._as_bitmap(getattr(rcv, name)())
                    if b is not None and not b.isRecycled():
                        return b
        return None

    def _lyr_full_mini_art(self, mc, pm, key):
        """The mini player's artwork, trying every place it can come from. The mini player's own cover view
        keeps the previous song's picture until it has switched, so it only counts once it is on this track
        (otherwise the page showed, and cached a look for, the wrong cover)."""
        # a "thumb" may still hold an earlier song's picture: the page loads its own thumbnail instead
        ready = (key is not None and getattr(self, "_cover_key", None) == key
                 and getattr(self, "_cover_src", None) == "bmp")
        rank = 2  # the track's own embedded picture
        if ready and getattr(self, "cover_biv", False):
            b = self._lyr_full_bitmap_of(self.cover)
            if b is not None:
                self._lfr = rank
                return b

        def used():
            u = getattr(self, "_bmp_used", None)
            return u[0] if u is not None and u[1] == key else None

        getters = [(2, lambda: self.p._emb_get(key)), (2, lambda: self.p._info_cover(mc, pm)), (2, used)]
        if ready:
            getters.insert(0, (rank, lambda: self.cover.getDrawable()))
        for r, get in getters:
            with tolerated():
                b = self._as_bitmap(get() or None)
                u = getattr(self, "_bmp_used", None)
                if b is not None and u is not None and u[1] != key and u[0] == b:
                    continue  # the player still holds another song's picture
                if b is not None and not b.isRecycled():
                    self._lfr = r
                    return b
        return None

    def _lyr_full_look(self):
        """Mirror the mini player's artwork, and colour the page from it."""
        st = self._lyr_full
        if st.get("swipe_busy") or self._lyr_full_pending(st):
            return  # the player still reports the old track; the preview on screen is the right one
        biv = st.get("cover")
        mc, pm = self._mini_playing()
        key = self._key(pm) if pm is not None else None
        self._lfr = 1
        bmp = self._lyr_full_mini_art(mc, pm, key)
        rank = self._lfr
        own = False
        if bmp is None and key is not None and st.get("own") == key:
            bmp = self._lyr_full_bitmap_of(biv)
            own = True
        if bmp is None:
            if key is not None and st.get("art_key") not in (None, key) and st.get("own") != key:
                st["art_copy"], st["art_key"], st["bmp"], st["art_rank"] = None, None, None, 0
                st["missing"] = 0
                with tolerated():
                    biv.getImageReceiver().clearImage()
                    biv.setImageDrawable(_cls("android.graphics.drawable.ColorDrawable")(0))
                st["glyph"].setVisibility(0)
            st["missing"] = st.get("missing", 0) + 1
            if st["missing"] == 2 and pm is not None:  # the mini player holds no bitmap: load it ourselves
                with tolerated():
                    if self._load_cover(biv, pm, 0, "512_512", True):
                        st["own"], st["bmp"] = key, None
            if st["missing"] == 8:  # no art so far: drop the previous song's backdrop and colours
                st["backdrop"].setImageBitmap(None)
                self._lyr_full_apply(self._lyr_full_default_pal())
            self._lyr_full_ph_sync(st)
            return
        st["missing"] = 0
        mark = (int(bmp.hashCode()), int(bmp.getGenerationId()))
        if mark == st.get("bmp"):
            if st.get("art_copy") is not None and self._lyr_full_bitmap_of(biv) is None:
                with tolerated():  # the view dropped its picture: put it back
                    biv.setImageBitmap(st["art_copy"])
                    st["hq"] = None
            self._lyr_full_hq()
            return
        shown = float(st.get("art_rank", 0)) if st.get("art_key") == key else 0.0
        if own:
            st["art_copy"] = None
            st["art_key"], st["art_rank"] = key, 1
            st["glyph"].setVisibility(8)
            with tolerated():  # the receiver's bitmap belongs to Telegram's cache: keep a copy of our own
                _remember_art(key, bmp.copy(_cls("android.graphics.Bitmap$Config").ARGB_8888, False), 1)
        elif key is not None and shown and st.get("art_copy") is not None and shown >= rank:
            pass  # this track's cover (often the sharp one) is already showing: don't swap in the small copy
        else:
            with tolerated():
                copy = bmp.copy(_cls("android.graphics.Bitmap$Config").ARGB_8888, False)
                biv.setImageBitmap(copy)
                self._lyr_full_art_fade(st, key)
                st["art_copy"], st["hq"], st["art_key"], st["art_rank"] = copy, None, key, rank
                st["glyph"].setVisibility(8)
                _remember_art(key, copy, rank)
            if shown:  # a better picture for the same track arrived: the colours must follow it too
                _LOOKS.pop(key, None)
                st["look_key"] = None
        st["bmp"] = mark
        res = _LOOKS.get(key) if key is not None else None
        if res is not None:
            _LOOKS.move_to_end(key)
            if st.get("look_key") != key:
                self._lyr_full_show_look(st, key, res)
            else:
                self._lyr_full_hq()
            return
        self._lyr_full_look_async(key, bmp)  # blur + palette run off the UI thread; the page recolours when done
        self._lyr_full_hq()

    def _lyr_full_crossfade(self, st, soft):
        """The new blurred cover melts into the old one instead of dipping to dark and back."""
        img = st["backdrop"]
        BD = _cls("android.graphics.drawable.BitmapDrawable")(self.act.getResources(), soft)
        old = img.getDrawable()
        st.pop("bd_td", None)
        if old is None:
            img.setImageDrawable(BD)
            img.setAlpha(_f(0.0))
            img.animate().alpha(_f(1.0)).setStartDelay(0).setDuration(600).start()
            return
        img.animate().cancel()
        img.setAlpha(_f(1.0))
        Drawable = _cls("android.graphics.drawable.Drawable")
        td = _cls("android.graphics.drawable.TransitionDrawable")(jarray(Drawable)([old, BD]))
        td.setCrossFadeEnabled(True)
        img.setImageDrawable(td)
        st["bd_td"] = td
        td.startTransition(820)

        def settle():  # drop the chain of old layers once the fade is over
            if self._lyr_full is st and st.get("bd_td") is td:
                img.setImageDrawable(BD)
                st.pop("bd_td", None)
        self.handler.postDelayed(self.Run(settle), 900)

    def _lyr_full_fade_colors(self, st, old, pal):
        """Background and text glide from the previous song's colours to the new ones."""
        if not old or old is pal:
            return
        with tolerated():
            st["cfade"].cancel()
        A = self._lyr_argb
        OA = _cls("android.animation.ObjectAnimator")
        parts = []
        for view, prop, key in (("root", "backgroundColor", "bg"), ("title", "textColor", "text"),
                                ("artist", "textColor", "sub"), ("cur", "textColor", "sub"),
                                ("rem", "textColor", "sub"), ("hover", "textColor", "sub"),
                                ("hsrc", "textColor", "text")):
            if old[key] != pal[key]:
                with tolerated():
                    parts.append(OA.ofArgb(st[view], prop, jarray(jint)([A(old[key]), A(pal[key])])))
        if not parts:
            return
        with tolerated():
            an = _cls("android.animation.AnimatorSet")()
            an.playTogether(jarray(_cls("android.animation.Animator"))(parts))
            an.setDuration(500)
            st["cfade"] = an
            an.start()

    def _lyr_full_show_look(self, st, key, res):
        if key is not None and self._motion_on():
            res = _VLOOKS.get(key, res)
        soft, pal = res
        self._lyr_full_crossfade(st, soft)
        st["look_key"] = key
        self._lyr_full_apply(pal)
        self._lyr_full_hq()
        self._lyr_full_prefetch_later(st, 900)  # neighbours wait until the change has finished animating

    def _lyr_full_look_async(self, key, bmp):
        """Compute a cover's backdrop and palette on a worker thread and cache it by track."""
        if key is None:
            res = _cover.render(bmp)  # nothing to cache it under: do it inline
            if res is not None and self._lyr_full:
                self._lyr_full_show_look(self._lyr_full, None, res)
            return
        if key in _LOOKS or key in _busy_looks:
            return
        px = _cover.sample(bmp)
        if not px:
            return
        _busy_looks.add(key)

        def work():
            res = None
            try:
                res = _cover.render_px(px)
            except Exception:
                res = None

            def finish():
                _busy_looks.discard(key)
                if res is None:
                    return
                _LOOKS[key] = res
                while len(_LOOKS) > _LOOK_MAX:
                    _LOOKS.popitem(last=False)
                st = self._lyr_full
                if st is None:
                    return
                with tolerated():
                    _, pm = self._mini_playing()
                    if pm is not None and self._key(pm) == key and st.get("look_key") != key:
                        self._lyr_full_show_look(st, key, res)
            run_on_ui_thread(finish)

        threading.Thread(target=work, daemon=True, name="smq-fulllook").start()

    # ---------- neighbours: get the next / previous track's look and sharp cover ready ----------
    def _lyr_full_prefetch_one(self, st, m, sharp):
        k = self._key(m)
        if k is None:
            return
        emb = None
        with tolerated():
            emb = self.p._emb_get(self.p._msg_key(m))
        if emb is None or emb is False:
            with tolerated():  # decode the file's embedded art into the shared cache, then come back
                self.p._emb_fetch(m, lambda: self._lyr_full_prefetch_done(st, m, sharp))
            return
        self._lyr_full_prefetch_done(st, m, sharp, emb)

    def _lyr_full_prefetch_done(self, st, m, sharp, emb=None):
        if self._lyr_full is not st:
            return
        k = self._key(m)
        if emb is None:
            with tolerated():
                emb = self.p._emb_get(self.p._msg_key(m))
        if emb is None or emb is False:
            return
        with tolerated():
            if k not in _LOOKS:
                self._lyr_full_look_async(k, emb)
        if sharp:
            with tolerated():
                self._lyr_full_hq_prefetch(st, m, k)

    @staticmethod
    def _lyr_full_hq_cap(want):
        return max(256, min(int(want), 1024))  # never decode / keep more than the cover can show

    @staticmethod
    def _lyr_full_hq_fresh(key, want):
        """The cached sharp cover is already as big as this screen can use."""
        b = _HQS.get(key)
        if b is None:
            return False
        with tolerated():
            if b.isRecycled():
                return False
            have = max(int(b.getWidth()), int(b.getHeight()))
            goal = min(_QueueEditorLyricsFull._lyr_full_hq_cap(want), int(_HQ_NAT.get(key, 10 ** 6)))
            return have >= goal * 0.9
        return False

    def _lyr_full_hq_get(self, m, key, want, done):
        """Calls done(bitmap or None) on the UI thread once the track's sharp cover is cached. The embedded
        picture is decoded and scaled on a worker, once per track, however many callers (prefetch, the open
        page, a skip) ask for it meanwhile. Returns False when the track has no local file to read."""
        if key is None:
            return False
        if self._lyr_full_hq_fresh(key, want):
            _HQS.move_to_end(key)
            done(_HQS[key])
            return True
        if key in _busy_hq:
            _hq_wait.setdefault(key, []).append(done)
            return True
        f = self.p._emb_file(m)
        if f is None:
            return False
        cap = self._lyr_full_hq_cap(want)
        _busy_hq.add(key)
        _hq_wait[key] = [done]
        self.p._emb_store()
        sem = self.p._emb_sem

        def work():
            bmp, native = None, 0
            try:
                with sem:
                    info = find_class("org.telegram.messenger.audioinfo.AudioInfo").getAudioInfo(f)
                    if info is not None:
                        bmp = info.getCover()
                if bmp is not None:
                    w, h = int(bmp.getWidth()), int(bmp.getHeight())
                    native = max(w, h)
                    if native > cap:
                        r = cap / float(native)
                        bmp = _cls("android.graphics.Bitmap").createScaledBitmap(
                            bmp, max(1, int(w * r)), max(1, int(h * r)), True)
            except Exception:
                bmp = None

            def finish():
                _busy_hq.discard(key)
                cbs = _hq_wait.pop(key, [])
                if bmp is not None:
                    _HQS[key] = bmp
                    _HQ_NAT[key] = native
                    _HQS.move_to_end(key)
                    while len(_HQS) > _HQ_MAX:
                        old, _ = _HQS.popitem(last=False)
                        _HQ_NAT.pop(old, None)
                for cb in cbs:
                    with tolerated():
                        cb(bmp)
            run_on_ui_thread(finish)

        threading.Thread(target=work, daemon=True, name="smq-fullhq").start()
        return True

    def _lyr_full_hq_prefetch(self, st, m, k):
        want = int(st.get("art_px", 0))
        if want <= 256 or mem_tight():
            return
        with tolerated():
            self._lyr_full_hq_get(m, k, want, lambda b: None)

    # ---------- caches kept warm between songs, and used the moment the page opens ----------
    _opened_once = False
    _last_art_px = 0

    def _lyr_full_warm(self, key, bmp, pm):
        """After the page has been opened once, every new song's backdrop / palette and sharp cover are
        prepared in the background, so the next opening (or skip) finds them cached."""
        if not _QueueEditorLyricsFull._opened_once or key is None:
            return
        if bmp is not None and key not in _LOOKS:
            self._lyr_full_look_async(key, bmp)
        want = int(_QueueEditorLyricsFull._last_art_px or 0)
        if pm is not None and want > 256 and not mem_tight():
            self._lyr_full_hq_get(pm, key, want, lambda b: None)

    def _lyr_full_seed(self, st, key):
        """Paint the page from the caches straight away (cover, backdrop, palette) instead of waiting for the
        first tick to find them."""
        if key is None:
            return
        biv = st.get("cover")
        got, rank = None, 3
        for cache in (_HQS, _SHOWN):
            c = cache.get(key)
            r_ = 3
            if cache is _SHOWN and c is not None:
                c, r_ = c
            with tolerated():
                if c is not None and not c.isRecycled():
                    got, rank = c, r_
                    cache.move_to_end(key)
                    break
        if got is None or rank < 2:  # a thumbnail-only copy must not hide the track's own embedded picture
            with tolerated():
                emb = self._as_bitmap(self.p._emb_get(key) or None)
                if emb is not None and not emb.isRecycled():
                    got, rank = emb, 2
        if got is None:
            with tolerated():
                mc, pm = self._mini_playing()
                if pm is not None and self._key(pm) == key:
                    self._lfr = 1
                    c = self._lyr_full_mini_art(mc, pm, key)
                    if c is not None:
                        got, rank = c.copy(_cls("android.graphics.Bitmap$Config").ARGB_8888, False), self._lfr
                        _remember_art(key, got, self._lfr)
        with tolerated():
            if got is not None and biv is not None:
                biv.setImageBitmap(got)
                st["art_copy"], st["art_key"], st["art_rank"] = got, key, rank
                st["glyph"].setVisibility(8)
            elif biv is not None:  # nothing cached anywhere: ask Telegram now, not after two ticks
                mc, pm = self._mini_playing()
                if pm is not None and self._load_cover(biv, pm, 0, "512_512", True):
                    st["own"], st["bmp"] = key, None
        if got is None or rank < 3:  # sharp copy now, not on the first tick: no visible swap after the page has opened
            with tolerated():
                mc_, pm_ = self._mini_playing()
                if pm_ is not None and self._key(pm_) == key:
                    self._lyr_full_hq_get(pm_, key, int(st.get("art_px", 0)) or 768,
                                          lambda b, st=st: self._lyr_full_look() if self._lyr_full is st else None)
        res = _LOOKS.get(key)
        if res is not None and st.get("look_key") != key:
            _LOOKS.move_to_end(key)
            with tolerated():
                self._lyr_full_show_look(st, key, res)

    def _lyr_full_shown(self, st, key):
        """This track is the one the page is showing (not an old one still reported while a skip settles)."""
        return (self._lyr_full is st and key is not None and st.get("key") == key
                and not st.get("swipe_busy") and not self._lyr_full_pending(st))

    def _lyr_full_apply(self, pal):
        st = self._lyr_full
        prev_pal = st.get("pal")
        st["pal"] = pal
        st["qstate"] = None  # the status chips are drawn in the palette's colours
        A = self._lyr_argb
        text, acc, bg = pal["text"], pal["acc"], pal["bg"]
        with tolerated():
            st["root"].setBackgroundColor(A(bg))
        with tolerated():
            st["dlg"].getWindow().setNavigationBarColor(A(bg))
        for k, c in (("title", text), ("artist", pal["sub"]), ("cur", pal["sub"]), ("rem", pal["sub"]),
                     ("hover", pal["sub"]), ("hsrc", text)):
            st[k].setTextColor(A(c))
        with tolerated():
            self._lyr_full_fade_colors(st, prev_pal, pal)
        for v in (st["exit"], st["menu"], st.get("search"), st["prev"], st["next"], st.get("tune")):
            if v is None:
                continue
            with tolerated():
                v.setColorFilter(A(text))
        with tolerated():
            st["song"].setColorFilter(A(pal["sub"]))  # the song menu matches the heart's idle tint
        for k in ("prev", "next"):
            self._lyr_full_tint_skip(st[k], text)
        with tolerated():
            st["play_bg"].setColor(A(acc))
        with tolerated():
            if st["pp"] is not None:
                st["pp"].setColor(A(bg))
            else:
                st["play"].setColorFilter(A(bg))
            st["play"].invalidate()
        if st.get("bar") is not None:
            with tolerated():
                CSL = _cls("android.content.res.ColorStateList")
                st["bar"].setProgressTintList(CSL.valueOf(A(acc)))
                st["bar"].setThumbTintList(CSL.valueOf(A(acc)))
                st["bar"].setProgressBackgroundTintList(CSL.valueOf(A(_rgba(text, 0x40))))
        self._lyr_full_repaint()
        with tolerated():  # decoration must never stop the page from opening
            self._lyr_full_glitter_build()

    def _lyr_full_repaint(self):
        """Recolour every lyric line after the palette changed (or on leaving the page)."""
        data = self.lyr_data
        if not data:
            return
        plain = data["kind"] == "plain"
        for i, tv in enumerate(self.lyr_views):
            with tolerated():
                if plain or i in self._lyr_hit_set or i in self.__dict__.get("lyr_sel", ()):
                    tv.setTextColor(self._lyr_argb(self.lyr_ct))
                elif i == self.lyr_active:
                    tv.setTextColor(self._lyr_argb(self._lyr_dim(True) if _fx.active(self, i) else self.lyr_ct))
                elif self._lyr_is_pers(i):
                    tv.setTextColor(self._lyr_argb(self._lyr_fade(self._lyr_target(i, self.lyr_active)[0])))
                else:
                    tv.setTextColor(self._lyr_argb(self._lyr_dim()))
        with tolerated():
            foot = self.lyr_col.getChildAt(int(self.lyr_col.getChildCount()) - 1)
            foot.setTextColor(self._lyr_argb(self.lyr_cs))
        self.lyr_word = -1
        _fx.rebuild_later(self)

    # ---------- menus ----------
    def _bar_audit(self, n):
        """After a page opened from the chat player bar closed: nothing of it may be left on screen, and the
        screen must have the input focus. If something is, repair it and show the blue screen with the facts."""
        from .. import debuglayer
        if self.__dict__.get("_bar_silent") or self._lyr_full:
            return  # the bar opened the page again meanwhile: the focus and the window belong to it, not leftovers
        lines, bad = [], False
        focus = True
        with tolerated():
            focus = bool(self.act.hasWindowFocus())
        showing = False
        with tolerated():
            showing = bool(self.dialog.isShowing())
        lines.append("check #%d: activity has focus=%s, hidden editor showing=%s, fullscreen open=%s, "
                     "p._editor is self=%s" % (n, focus, showing, bool(self._lyr_full),
                                               getattr(self.p, "_editor", None) is self))
        if showing:
            bad = True
            with tolerated():
                self.dialog.getWindow().getDecorView().setAlpha(1.0)
            with tolerated():
                self.dialog.dismiss()
            lines.append("repair: the hidden editor window was still on screen: dismissed it")
        if not focus:
            bad = True
            lines.append("input focus is held by another window (this is what blocks touches)")
        with tolerated():
            wm = find_class("android.view.WindowManagerGlobal").getInstance()
            lines.append("windows: " + ", ".join(str(x) for x in wm.getViewRootNames()))
        with tolerated():
            lines.append(debuglayer.fragment_chain())
        if bad:  # repaired above; often just another window (shade, dialog) holding focus: log only
            debuglayer.note("fullscreen leftovers: " + " | ".join(lines)[:180])

    def _lyr_full_bars_hidden(self):
        return bool(self.p.get_setting("fp_hide_bars", False))

    def _lyr_full_gesture_nav(self):
        with tolerated():
            res = self.act.getResources()
            rid = int(res.getIdentifier("config_navBarInteractionMode", "integer", "android"))
            return rid != 0 and int(res.getInteger(rid)) == 2
        return False

    def _lyr_full_hidden_flags(self):
        # optionally keep the gesture handle: Android then takes navigation gestures on the first swipe
        keep = bool(self.p.get_setting("fp_gesture_handle", False)) and self._lyr_full_gesture_nav()
        return _IMMERSIVE_HIDDEN & ~0x2 if keep else _IMMERSIVE_HIDDEN

    def _lyr_full_sys_zone(self, x, y):
        """True where a touch starts on a system gesture: the top edge, or the bottom / sides with gesture
        navigation."""
        with tolerated():
            real = _cls("android.util.DisplayMetrics")()
            self.act.getWindowManager().getDefaultDisplay().getRealMetrics(real)
            if y < self.dp(32):
                return True
            if not self._lyr_full_gesture_nav():
                return False
            edge = self.dp(24)
            return y > int(real.heightPixels) - self.dp(40) or x < edge or x > int(real.widthPixels) - edge
        return False

    def _lyr_full_bars_apply(self):
        """Fullscreen on: hide the status and navigation bars (a swipe from the edge shows them briefly)."""
        st = self._lyr_full
        if not st:
            return
        with tolerated():
            st["dlg"].getWindow().getDecorView().setSystemUiVisibility(
                self._lyr_full_hidden_flags() if self._lyr_full_bars_hidden() else _IMMERSIVE)
        for ms in (250, 900):  # the controls follow the navigation bar in and out
            self.handler.postDelayed(self.Run(lambda: self._lyr_full_fit_nav(st)), ms)

    def _lyr_full_toggle_bars(self):
        self.p.set_setting("fp_hide_bars", not self._lyr_full_bars_hidden())
        self._lyr_full_bars_apply()

    def _lyr_full_menu(self):
        st = self._lyr_full
        if not st:
            return
        if st["page"] != "lyrics":
            self._lyr_full_settings_menu()
            return
        from ..sheets import _ActionSheet
        centered = bool(self._lyr_centered())
        pref, custom = {}, ""
        with tolerated():
            pref = self._lyr_pref(self.lyr_key) if self.lyr_key is not None else {}
        with tolerated():
            custom = self._lyr_custom_label(self.lyr_key) or ""
        # the four switches sit in one hero row; then source, search and sync
        hero = [
            (strings("lyrics_center"), self._lyr_toggle_center, False, None, centered),
            (strings("lyrics_translate"), self._lyr_tr_menu, False, None),
            (strings("motion_art"), self._motion_toggle, False, None, self._motion_on()),
            (strings("lyrics_auto_rotate"), self._lyr_full_toggle_rotate, False, None, self._lyr_full_rotate()),
        ]
        off = self._lyr_fmt_off(self.lyr_off) if self.lyr_off else ""
        opts = [
            (strings("lyrics_text_size"), "", False, self._lyr_full_size_menu, "%d%%" % round(st["k"] * 100)),
            (strings("lyrics_mini_line"), "", False, self._lyr_pick_mini,
             self._lyr_mini_label(_live.mini_mode(self.p))),
            None,
            (strings("lyrics_source"), "", False, self._lyr_pick_source),
            (strings("lyrics_search_edit"), "", False, self._lyr_search_dialog, custom),
            (strings("lyrics_sync"), "", False, self._lyr_sync_dialog, off),
        ]
        if pref:
            opts += [None, (strings("lyrics_reset_track"), "", True, self._lyr_reset_track)]
        _ActionSheet(self.p, self.act).show_sheet(strings("lyrics_options"), self._title_of_key(), opts, quick=hero)

    def _lyr_full_settings_menu(self):
        """The pill's settings button: how the fullscreen player behaves."""
        from ..sheets import _ActionSheet
        on, off = strings("state_on"), strings("state_off")
        opts = [
            (strings("fullscreen_bars"), "", False, self._lyr_full_toggle_bars,
             on if self._lyr_full_bars_hidden() else off, self._lyr_full_bars_hidden),
            (strings("lyrics_auto_rotate"), "", False, self._lyr_full_toggle_rotate,
             on if self._lyr_full_rotate() else off, self._lyr_full_rotate),
            (strings("fp_keep_awake"), "", False, self._lyr_full_toggle_awake,
             on if self._lyr_full_awake() else off, self._lyr_full_awake),
            (strings("motion_art"), "", False, self._motion_toggle,
             on if self._motion_on() else off, self._motion_on),
            None,
            (strings("open_telegrams_player"), strings("the_built_in_full_player"), False, self._menu_tg_player),
            (strings("open_music_settings"), strings("configure_music"), False, self.p._open_plugin_settings),
        ]
        _ActionSheet(self.p, self.act).show_sheet(strings("fp_options"), self._title_of_key(), opts)

    def _lyr_full_tint_skip(self, iv, color):
        """Previous / next are Lottie icons: a colour filter never reaches their layers."""
        c = self._lyr_argb(color)
        done = False
        with tolerated():
            for layer in ("Triangle 3", "Triangle 4", "Rectangle 4"):
                iv.setLayerColor(layer, c)
            done = True
        if not done:
            with tolerated():
                iv.setColorFilter(c)

    def _lyr_full_awake(self):
        return bool(self.p.get_setting("fp_keep_awake", True))

    def _lyr_full_toggle_awake(self):
        self.p.set_setting("fp_keep_awake", not self._lyr_full_awake())
        st = self._lyr_full
        if st:
            with tolerated():
                self._lyr_full_awake_apply(st["dlg"].getWindow())

    def _lyr_full_awake_apply(self, w):
        if self._lyr_full_awake():
            w.addFlags(128)  # FLAG_KEEP_SCREEN_ON
        else:
            w.clearFlags(128)

    def _lyr_full_rotate(self):
        return bool(self.p.get_setting("lyrics_full_rotate", True))

    def _lyr_full_orient(self):
        """Auto-rotate on: follow the sensor. Off: lock the screen the way it is right now."""
        with tolerated():
            self.act.setRequestedOrientation(10 if self._lyr_full_rotate() else 14)

    def _lyr_full_toggle_rotate(self):
        self.p.set_setting("lyrics_full_rotate", not self._lyr_full_rotate())
        if self._lyr_full:
            self._lyr_full_orient()

    def _lyr_full_song_menu(self):
        with tolerated():
            self._mini_menu()  # the same actions as the main player's song menu

    def _lyr_full_hq(self):
        """Replace the mini player's small cover (the embedded-art cache is capped at 256px) with the
        sharpest artwork we can find, sized for the big cover. The small picture stays as the
        placeholder, so a slow or failed load never leaves the cover empty."""
        st = self._lyr_full
        if not st or st.get("cover") is None or st.get("art_copy") is None:
            return
        if st.get("swipe_busy") or self._lyr_full_pending(st):
            return
        if int(st["w"]) <= int(st["h"]) and st["page"] != "player":
            return  # a 48dp thumbnail needs nothing better
        key = st.get("key")
        want = int(st.get("art_px", 0))
        if key is None or want <= 0 or st.get("hq") == (key, want) or st.get("art_key") != key:
            return
        with tolerated():
            small = st["art_copy"]
            have = max(int(small.getWidth()), int(small.getHeight()))
            if have >= want * 0.9:
                return
            mc, pm = self._mini_playing()
            if pm is None or self._key(pm) != key:
                return
            st["hq"] = (key, want)
            cached = _HQS.get(key)
            if cached is not None and max(int(cached.getWidth()), int(cached.getHeight())) > have * 1.2:
                _HQS.move_to_end(key)
                self._lyr_full_hq_put(st, key, cached, want)
                return
            with tolerated():  # the player's own decoded cover is often larger than the cached one
                b = self._as_bitmap(self.p._info_cover(mc, pm) or None)
                if b is not None and not b.isRecycled() and max(int(b.getWidth()), int(b.getHeight())) > have * 1.2:
                    self._lyr_full_hq_put(st, key, b, want)
                    return
            if self._lyr_full_hq_embedded(st, pm, key, want, have):
                return
            self._lyr_full_hq_remote(st, pm, key, small, want, have)

    def _lyr_full_hq_put(self, st, key, bmp, want):
        """Show a sharper bitmap on the big cover, if that track is still the one on the page."""
        if not self._lyr_full_shown(st, key):
            return
        w, h = int(bmp.getWidth()), int(bmp.getHeight())
        cap = self._lyr_full_hq_cap(want)
        if max(w, h) > cap:  # only the player's own (big) bitmap gets here unscaled
            r = cap / float(max(w, h))
            bmp = _cls("android.graphics.Bitmap").createScaledBitmap(
                bmp, max(1, int(w * r)), max(1, int(h * r)), True)
        st["cover"].setImageBitmap(bmp)
        st["art_copy"], st["art_key"], st["art_rank"] = bmp, key, 3
        _remember_art(key, bmp)
        st["glyph"].setVisibility(8)
        if key not in _HQS or max(int(bmp.getWidth()), int(bmp.getHeight())) > max(
                int(_HQS[key].getWidth()), int(_HQS[key].getHeight())):
            _HQS[key] = bmp
        _HQS.move_to_end(key)
        while len(_HQS) > _HQ_MAX:
            old, _ = _HQS.popitem(last=False)
            _HQ_NAT.pop(old, None)

    def _lyr_full_hq_embedded(self, st, pm, key, want, have):
        """The file's embedded picture at full size, decoded off the UI thread (shared with the prefetch)."""
        def done(bmp):
            with tolerated():
                if not self._lyr_full_shown(st, key):
                    return  # the song changed while it decoded: never paint it over the new one
                if bmp is not None and max(int(bmp.getWidth()), int(bmp.getHeight())) > have * 1.2:
                    self._lyr_full_hq_put(st, key, bmp, want)
                else:
                    self._lyr_full_hq_remote(st, pm, key, st["art_copy"], want, have)
        return self._lyr_full_hq_get(pm, key, want, done)

    def _lyr_full_hq_remote(self, st, pm, key, small, want, have):
        """The track's largest Telegram thumbnail, or its artwork url."""
        if self._lyr_full is not st or small is None:
            return
        IL = find_class("org.telegram.messenger.ImageLocation")
        loc = None
        doc = pm.getDocument()
        if doc is not None:
            size = self._best_thumb(doc, True)
            if size is not None:
                side = 0
                with tolerated():
                    side = max(int(size.w), int(size.h))
                if side == 0 or side > have * 1.2:
                    loc = IL.getForDocument(size, doc)
        if loc is None:
            with tolerated():
                url = pm.getArtworkUrl(False)
                if url and str(url).strip():
                    loc = IL.getForPath(str(url))
        if loc is None:
            return
        hold = _cls("android.graphics.drawable.BitmapDrawable")(self.act.getResources(), small)
        d = max(96, int(want / max(0.5, float(self.density))))
        st["cover"].setImage(loc, "%d_%d" % (d, d), hold, pm)

    def _lyr_full_size_menu(self):
        from ..sheets import _ActionSheet
        st = self._lyr_full
        if not st:
            return
        opts = [("%d%%" % round(k * 100), "", False, lambda v=k: self._lyr_full_set_size(v),
                 "radio_on" if k == st["k"] else "radio_off") for k in _SCALES]
        _ActionSheet(self.p, self.act).show_sheet(strings("lyrics_text_size"), "", opts)

    # ---------- beat-reactive glitter ----------
    def _lyr_full_glitter_build(self):
        st = self._lyr_full
        layer, sw, sh = st["glit"], st["w"], st["h"]
        A, dp = self._lyr_argb, self.dp
        pal = st.get("pal") or self._lyr_full_default_pal()
        FLP = _cls("android.widget.FrameLayout$LayoutParams")
        # almost white, with only a hint of the cover's hues
        tones = [_mix(c, -1, 0.82) for c in pal["tones"]] + [-1]
        dim = (int(sw), int(sh), int(self.density * 100))
        if st.get("bits") and st.get("glit_dim") == dim:  # same screen: just recolour the existing specks
            for b in st["bits"]:
                with tolerated():
                    b[0].setColorFilter(A(_rgba(random.choice(tones), 0xFF)))
            return
        for an in st.pop("glit_anims", None) or ():
            with tolerated():
                an.cancel()
        layer.removeAllViews()
        with tolerated():  # layer alpha applies per dot, no full-screen offscreen buffer
            layer.forceHasOverlappingRendering(False)
        st["glit_dim"] = dim
        bits = []
        for _ in range(_DOTS):
            s = int(round(max(2, dp(100) * random.uniform(1.3, 2.4) / 100.0)))
            v = _cls("android.widget.ImageView")(self.act)
            v.setImageBitmap(_ic.bitmap("dot", 64))
            v.setColorFilter(A(_rgba(random.choice(tones), 0xFF)))
            x, y = random.uniform(0, sw), random.uniform(0, sh)
            vy = (sh + s) / random.uniform(22.0, 40.0)  # px per second: a slow float
            vx = vy * random.uniform(-0.25, 0.25)  # its own straight heading
            alpha, twinkle = random.uniform(0.45, 0.95), random.uniform(1.2, 3.5)
            layer.addView(v, FLP(s, s, 51))
            v.setTranslationX(_f(x))
            v.setTranslationY(_f(y))
            v.setAlpha(_f(alpha * 0.5))
            bits.append([v, x, y, vx, vy, s, alpha, twinkle, random.uniform(0, 6.28)])
        st["bits"] = bits
        clock = {"last": time.monotonic(), "t": 0.0, "boost": 0.0, "n": 0}

        def step(_fraction):
            if self._lyr_full is not st:
                return
            now = time.monotonic()
            dt = now - clock["last"]
            if dt < 0.014:  # about 60 updates a second is enough
                return
            clock["last"], dt = now, min(dt, 0.05)  # no leap after a pause
            # a beat only changes speed: every dot accelerates along its own heading, then eases off
            kick = st.get("glit_kick", 0.0)
            st["glit_kick"] = kick * (0.5 ** (dt / 0.08))  # a short burst, then calm
            clock["boost"] += (kick - clock["boost"]) * min(1.0, dt / 0.03)
            move = dt * (1.0 + 5.0 * clock["boost"])
            clock["t"] += dt
            clock["n"] += 1
            glow = clock["n"] % 4 == 0
            for b in bits:
                v, x, y, vx, vy, s = b[:6]
                x, y = x + vx * move, y - vy * move
                if y < -s:  # off the top: come back from below
                    x, y = random.uniform(0, sw), float(sh)
                elif x < -s:
                    x = float(sw)
                elif x > sw:
                    x = float(-s)
                b[1], b[2] = x, y
                v.setTranslationX(_f(x))
                v.setTranslationY(_f(y))
                if glow:
                    v.setAlpha(_f(b[6] * (0.6 + 0.4 * math.sin(clock["t"] * b[7] + b[8]))))

        an = _cls("android.animation.ValueAnimator").ofFloat(jarray(jfloat)([_f(0.0), _f(1.0)]))
        an.setDuration(1000)
        an.setRepeatCount(-1)
        an.addUpdateListener(_anim_proxy()(step))
        an.start()
        st["glit_anims"] = [an]
        perfmon.track_anim(an, "glitter")
        st["glit_on"] = True

    def _lyr_full_glitter_run(self, st, on):
        if st.get("glit_on") == on:
            return
        st["glit_on"] = on
        for an in st.get("glit_anims") or ():
            with tolerated():
                an.resume() if on else an.pause()

    def _lyr_full_tick(self, st):
        if self._lyr_full is not st:
            return
        run = st.get("tick_run")
        if run is None:  # one Runnable per page, not a new Java proxy every tick
            run = st["tick_run"] = self.Run(lambda: self._lyr_full_tick(st))
        self.handler.removeCallbacks(run)  # never two chains
        with tolerated():
            if int(st["root"].getWindowVisibility()) != 0:  # app in the background
                self._lyr_full_glitter_run(st, False)
                self.handler.postDelayed(run, 500)
                return
        with tolerated():  # watchdog: whatever killed the lyrics / progress tick, bring it back
            if time.monotonic() - self.__dict__.get("_lyr_alive", 0.0) > 2.0:
                self._lyr_alive = time.monotonic()
                self._lyr_running = False
                self._lyr_start()
        with tolerated():
            self._lyr_full_arrange()
        with tolerated():
            frag = get_last_fragment()
            if frag is not None:
                if st.get("frag") is None:
                    st["frag"] = frag
                elif not frag.equals(st["frag"]):
                    self.p._leave_fullscreen()
                    return
        with tolerated():
            since = st.get("want_lyrics")
            if since is not None:
                age = time.monotonic() - since
                if age > 8.0:
                    st.pop("want_lyrics")
                elif age > 0.6 and not st.get("dragging") and not st.get("leaving") \
                        and self._lyr_full_ready(self._mini_playing()[1]):
                    self._lyr_full_page("lyrics")
        with tolerated():
            self._lyr_full_idle_check(st)
        with tolerated():
            if st.get("dock_on"):
                if st.get("more_open") and time.monotonic() - st.get("idle_t", 0.0) > 4.0:
                    self._lyr_full_more(st, False)
        st["pt"] = st.get("pt", 0) + 1
        settled = False
        with tolerated():
            k = self._key(self._mini_playing()[1])
            settled = (k is not None and st.get("art_key") == k and st.get("look_key") == k
                       and not st.get("missing") and not self._lyr_full_pending(st))
        if not st.get("dragging") and not st.get("swipe_busy") and (st["pt"] % 4 == 1 or not settled):  # cover, buttons, video: 3 times a second once everything is in place
            with tolerated():
                self._lyr_full_look()
            with tolerated():  # no-op until the neighbouring tracks change
                if not self._lyr_full_pending(st):  # the neighbours need not wait for this cover
                    self._lyr_full_prefetch(st)
            with tolerated():  # colours that missed the change (early return, or computed before the switch)
                key_ = st.get("key")
                if key_ is not None and st.get("look_key") != key_ and st.get("art_key") == key_ \
                        and st.get("art_copy") is not None:
                    res_ = _LOOKS.get(key_)
                    if res_ is not None:
                        self._lyr_full_show_look(st, key_, res_)
                    else:
                        self._lyr_full_look_async(key_, st["art_copy"])
            with tolerated():
                self._lyr_full_pill_state()
            with tolerated():
                self._motion_tick(st)
        with tolerated():
            mc, pm = self._mini_playing()
            paused = pm is None or bool(mc.isMessagePaused())
            self._lyr_full_glitter_run(st, not paused)
            if not paused and not st.get("beat_on"):
                st["beat_on"] = True
                self._lyr_full_beat(st)
        self.handler.postDelayed(run, _TICK)

    def _lyr_full_beat(self, st):
        """Listens often, but only starts an animation when something changes: Android draws the frames
        in between, so the motion stays smooth at the screen's own refresh rate."""
        if self._lyr_full is not st:
            return
        with tolerated():
            mc, pm = self._mini_playing()
            if pm is None or mc.isMessagePaused() or int(st["root"].getWindowVisibility()) != 0:
                st["beat_on"] = False  # the page tick starts it again
                return
            if not st.get("dragging") and not st.get("swipe_busy"):
                beat = st["beat"]
                energy, hit = beat.read(not beat.live() and self._lyr_full_word(st, pm))
                rose, st["beat_hit"] = hit > st.get("beat_hit", 0.0) + 0.25, hit
                now = time.monotonic()
                rest = 0.4 + energy * 0.3
                if rose:  # brighten quickly and push the specks forward
                    if now - st.get("kick_t", 0.0) >= (0.28 if beat.live() else 0.5):
                        st["glit_kick"], st["kick_t"] = hit, now
                    self._lyr_full_pulse(st, min(1.0, rest + hit * 0.5), 70)
                    st["beat_fall"], st["beat_next"] = True, now + 0.07
                elif now >= st.get("beat_next", 0.0):  # ...then ease back, and follow the loudness
                    fall = st.pop("beat_fall", False)
                    self._lyr_full_pulse(st, rest, 300)
                    st["beat_next"] = now + (0.3 if fall else 0.25)
        run = st.get("beat_run")
        if run is None:
            run = st["beat_run"] = self.Run(lambda: self._lyr_full_beat(st))
        self.handler.postDelayed(run, 45)

    def _lyr_full_pulse(self, st, alpha, ms):
        # brightness only: scaling the layer threw every dot outwards and back
        st["glit"].animate().alpha(_f(alpha)).setDuration(ms).start()

    # ---------- idle: controls fold away, lyrics fill the page; any touch / scroll brings them back ----------
    _IDLE_S = 6.0

    def _lyr_full_ui_views(self, st):
        lyrics = st.get("page") == "lyrics"
        head = st.get("hcol")  # the queue name folds away with the controls
        if st.get("dock_on"):
            # on the landscape lyrics page the header is already hidden: don't let "show" revive it
            return [st["dock"]] + ([st["actions"]] if lyrics else [head] if head is not None else [])
        views = [st[k] for k in ("ctl", "grip", "arow") if st.get(k) is not None]  # seek bar, heart and menu stay
        if head is not None and head.getVisibility() != 8:
            views.append(head)
        return views

    def _lyr_full_poke(self):
        st = self._lyr_full
        if not st:
            return
        st["idle_t"] = time.monotonic()
        if st.get("ui_hidden"):
            self._lyr_full_ui(st, True)

    def _lyr_full_idle_check(self, st):
        if st.get("ui_hidden") or not (st.get("dock_on") or (st.get("page") == "lyrics" and self.lyr_data)):
            return
        if (st.get("seeking") or st.get("dragging") or st.get("swipe_busy") or st.get("leaving") or self.lyr_search_on
                or self.__dict__.get("lyr_sel_mode") or self.__dict__.get("lyr_touch")):
            st["idle_t"] = time.monotonic()
            return
        if time.monotonic() - st.get("idle_t", 0.0) > self._IDLE_S:
            self._lyr_full_ui(st, False)

    def _lyr_full_ui_reset(self, st):
        was = st.get("ui_hidden")
        st["ui_hidden"] = False
        st["idle_t"] = time.monotonic()
        if not was:
            return
        an = st.pop("pad_anim", None)
        if an is not None:
            with tolerated():
                an.cancel()
        for v in self._lyr_full_ui_views(st):
            with tolerated():
                v.animate().cancel()
                v.setAlpha(1.0)
                v.setTranslationY(0.0)
                v.setVisibility(0)
        for v in [st["foot"], st["trow"], st["seek"]] + ([st["top"], self.lyr_sv] if st.get("top") is not None else []):
            with tolerated():
                v.animate().cancel()
                v.setTranslationY(0.0)

    def _lyr_full_pad_to(self, st, target, dur):
        sv = self.lyr_sv
        old = st.pop("pad_anim", None)
        if old is not None:
            with tolerated():
                old.cancel()
        b0 = int(sv.getPaddingBottom())
        if b0 == target:
            return
        l, t, r = int(sv.getPaddingLeft()), int(sv.getPaddingTop()), int(sv.getPaddingRight())
        an = _cls("android.animation.ValueAnimator").ofFloat(jarray(jfloat)([_f(0.0), _f(1.0)]))
        an.setDuration(dur)
        an.setInterpolator(self._lyr_ease())

        def step(f):
            if self._lyr_full is not st:
                return
            f = float(f)
            sv.setPadding(l, t, r, int(b0 + (target - b0) * f))
            if f >= 0.999:
                self.handler.post(self.Run(self._lyr_full_recenter))
        an.addUpdateListener(_anim_proxy()(step))
        st["pad_anim"] = an
        an.start()

    def _lyr_full_ui(self, st, show):
        """Hide (idle) or bring back the player controls; the cover and the title stay."""
        if bool(st.get("ui_hidden")) == (not show):
            return
        st["ui_hidden"] = not show
        st["idle_t"] = time.monotonic()
        dp, ease = self.dp, self._lyr_ease()
        land = st["w"] > st["h"]
        dur = 300 if show else 420
        foot, trow = st["foot"], st["trow"]
        dy, pad_to = 0.0, None
        if not show:
            with tolerated():
                if land:  # title row and progress bar stay where they are; the controls below fold away
                    dy = 0.0
                else:  # title row + progress bar settle at the bottom edge and the lyrics take the freed room
                    dy = float(max(0, int(foot.getHeight()) - int(foot.getPaddingBottom())
                                   - int(st["seek"].getBottom()) - dp(4)))
                    pad_to = int(foot.getHeight() - dy + dp(8))
        movers = [(trow if land else foot, dy)]
        if st.get("dock_on"):  # the bar settles at the bottom edge, cover and title drift to the middle
            drop = 0.0 if show else float(st["dock"].getHeight())
            movers = [(st["seek"], drop), (st["top"], drop / 2), (self.lyr_sv, drop / 2)]
        for mover, y in movers:
            with tolerated():
                mover.animate().cancel()
                mover.animate().translationY(_f(y)).setStartDelay(0).setDuration(dur).setInterpolator(ease).start()
        for v in self._lyr_full_ui_views(st):
            with tolerated():
                v.animate().cancel()
                if show:
                    v.setVisibility(0)
                    v.animate().alpha(_f(1.0)).translationY(_f(0.0)).setStartDelay(60).setDuration(dur)\
                        .setInterpolator(ease).start()
                else:
                    v.animate().alpha(_f(0.0)).translationY(_f(dp(10))).setStartDelay(0).setDuration(260)\
                        .setInterpolator(ease)\
                        .withEndAction(self.Run(lambda v=v: v.setVisibility(4) if st.get("ui_hidden") else None)).start()
        if not land:
            target = pad_to if not show else st.get("pad_b")
            if target is not None:
                with tolerated():
                    self._lyr_full_pad_to(st, int(target), dur)

    def _lyr_full_word(self, st, pm):
        """True when a new sung word / line starts (the fallback pulse without audio access)."""
        with tolerated():
            ts = self.lyr_data["_ts"]
            i = self.lyr_active
            if not 0 <= i < len(ts):
                return False
            words = self.lyr_data["lines"][i].get("w") or ()
            pos = float(pm.audioProgress) * float(pm.getDuration()) * 1000.0
            mark = (i, sum(1 for w in words if w[0] <= pos))
            if mark != st.get("mark"):
                st["mark"] = mark
                return True
        return False

    # ---------- layout: portrait / landscape ----------
    def _lyr_full_put(self, parent, v, lp):
        old = v.getParent()
        if old is not None:
            old.removeView(v)
        parent.addView(v, lp)

    def _lyr_full_fit_nav(self, st):
        """Controls clear of the navigation bar when the window is drawn under it."""
        if self._lyr_full is not st:
            return
        with tolerated():
            root = st["root"]
            ins = root.getRootWindowInsets()
            if ins is None:
                return
            nav = int(ins.getStableInsetBottom())
            loc = jarray(jint)(2)
            root.getLocationOnScreen(loc)
            real = _cls("android.util.DisplayMetrics")()
            self.act.getWindowManager().getDefaultDisplay().getRealMetrics(real)
            under = nav > 0 and abs(int(loc[1]) + int(root.getHeight()) - int(real.heightPixels)) <= 2
            il = int(ins.getStableInsetLeft())
            ir = int(ins.getStableInsetRight())
            with tolerated():
                cut = ins.getDisplayCutout()
                if cut is not None:
                    il, ir = max(il, int(cut.getSafeInsetLeft())), max(ir, int(cut.getSafeInsetRight()))
            if self._lyr_full_bars_hidden():
                il = ir = 0
            if (il, ir) != st.get("insets", (0, 0)):
                st["insets"] = (il, ir)
                if int(root.getWidth()) > int(root.getHeight()):
                    self._lyr_full_arrange(True)  # landscape: keep the controls clear of the bar / notch at the sides
            pad = nav if under and not self._lyr_full_bars_hidden() else 0
            if pad != st.get("nav_pad", 0):
                st["nav_pad"] = pad
                st["foot"].setPadding(self.dp(14), self.dp(46), self.dp(14), self.dp(20) + pad)
                if int(root.getWidth()) > int(root.getHeight()):
                    self._lyr_full_arrange(True)

    def _lyr_full_ctl_restore(self, st):
        """The dock borrows the transport buttons; give them back in their original order."""
        row = st.get("arow")
        if row is not None:  # the dock keeps the pill folded away: undo that for the other layouts
            row.animate().cancel()
            row.setVisibility(0)
            row.setAlpha(1.0)
            row.setTranslationX(_f(0.0))
        st["more_open"] = False
        st["col"].setVisibility(0)
        ctl = st["ctl"]
        kids = st.get("ctl_kids")
        if kids is None:
            st["ctl_kids"] = [(ctl.getChildAt(i), ctl.getChildAt(i).getLayoutParams())
                              for i in range(int(ctl.getChildCount()))]
        elif int(ctl.getChildCount()) != len(kids):
            ctl.removeAllViews()
            for v, lp in kids:
                self._lyr_full_put(ctl, v, lp)

    def _lyr_full_more(self, st, show):
        """The arrow unfolds the extra actions; they fold back on their own."""
        row, more = (st or {}).get("arow"), (st or {}).get("more")
        if row is None or more is None:
            return
        show = not st.get("more_open") if show is None else show
        st["more_open"] = show
        st["idle_t"] = time.monotonic()
        ease, shift = self._lyr_ease(), _f(self.dp(36))
        more.animate().rotation(_f(270.0 if show else 90.0)).setDuration(260).setInterpolator(ease).start()
        row.animate().cancel()
        if show:
            row.setAlpha(0.0)
            row.setTranslationX(shift)
            row.setVisibility(0)
            row.animate().alpha(1.0).translationX(0.0).setStartDelay(0).setDuration(260).setInterpolator(ease)\
                .withEndAction(None).start()
        else:
            row.animate().alpha(0.0).translationX(shift).setStartDelay(0).setDuration(200).setInterpolator(ease)\
                .withEndAction(self.Run(lambda: None if st.get("more_open") else row.setVisibility(4))).start()

    def _lyr_full_dock(self, st, w, h, sbh):
        """Landscape player: returns the cover size."""
        dp, LP, put = self.dp, self.LP, self._lyr_full_put
        LL = _cls("android.widget.LinearLayout")
        side = st["side"]
        il, ir = st.get("insets", (0, 0))
        nav = int(st.get("nav_pad", 0))
        top_pad = (0 if self._lyr_full_bars_hidden() else sbh) + dp(16)
        z = max(1.0, min(1.4, float(h) / max(1, dp(440))))  # tablets get bigger type and buttons
        st["zoom"] = z
        px = lambda v: dp(int(v * z))
        side.setLayoutParams(_cls("android.widget.FrameLayout$LayoutParams")(-1, -1, 3))
        side.setPadding(il + dp(28), top_pad, ir + dp(28), dp(10) + nav)
        art = max(dp(96), min(int(w * 0.36), int(h) - top_pad - nav - dp(10) - px(80) - px(54)))

        top, dock, info = LL(self.act), LL(self.act), LL(self.act)
        info.setOrientation(1)
        top.setGravity(16)
        dock.setGravity(16)
        for box in (top, dock, info, side):
            box.setClipChildren(False)
        a = LP(art, art)
        a.setMargins(dp(6), 0, px(28), 0)
        put(top, st["art_box"], a)
        put(top, info, LP(0, -2, 1.0))
        st["hcol"].setVisibility(0)
        st["hcol"].setGravity(3)  # the queue header reads from the left, like the title under it
        for i in range(int(st["hcol"].getChildCount())):
            st["hcol"].getChildAt(i).setGravity(3)
        hlp = LP(-1, -2)
        hlp.setMargins(0, 0, 0, dp(6))  # air between the queue info and the track
        put(info, st["hcol"], hlp)
        put(info, st["col"], LP(-1, -2))
        if st["page"] == "lyrics":  # the lyrics stand in for the track info
            st["hcol"].setVisibility(4)
            st["col"].setVisibility(4)

        kids = st["ctl_kids"]  # shuffle, gap, prev, gap, play, gap, next, gap, repeat
        shuffle, prev, play, nxt, repeat = [kids[i][0] for i in (0, 2, 4, 6, 8)]
        for v, size in ((prev, 52), (play, 64), (nxt, 52), (shuffle, 46), (repeat, 46), (st["like"], 42)):
            lp = LP(px(size), px(size))
            lp.setMargins(-px(12) if v is prev else 0, 0, px(8), 0)  # glyph edge on the bar's start
            put(dock, v, lp)
        put(dock, self._lyr_full_gap(), LP(0, 1, 1.0))
        row = st.get("arow")
        if row is not None:
            n = int(row.getChildCount())
            used = px(60 * 2 + 76 + 56 * 2 + 48 * 2 + 36)
            room = int(w) - il - ir - dp(56) - used
            for i in range(n):
                row.getChildAt(i).setLayoutParams(LP(0, px(52), 1.0))
            put(dock, row, LP(max(0, min(room, n * px(52))), px(52)))
            row.setVisibility(4)  # folded until the arrow is tapped
            more = st.get("more")
            if more is None:
                # an icon, not a text glyph, so it centres like its neighbours; turned to point left
                more = st["more"] = self._glyph_icon(("msg_go_down", "arrow_more", "ic_ab_back"), self.c_text, pad=12)
                more.setContentDescription(strings("fp_options"))
                more.setOnClickListener(self.Click(lambda v: self._lyr_full_more(self._lyr_full, None)))
                self._lyr_full_press(more)
            more.setRotation(_f(90.0))
            put(dock, more, LP(px(48), px(48)))
        if st.get("song") is not None:
            put(dock, st["song"], LP(px(48), px(48)))

        put(side, top, LP(-1, 0, 1.0))
        put(side, st["seek"], LP(-1, -2))
        edge = LP(-1, px(72))
        edge.setMargins(dp(6), 0, dp(6), 0)
        if st.get("song") is not None:
            lp = st["song"].getLayoutParams()
            lp.setMargins(0, 0, -px(12), 0)
            st["song"].setLayoutParams(lp)
        put(side, dock, edge)
        # where the lyrics go: right of the cover, under the title
        area = int(h) - top_pad - nav - dp(10) - px(54) - px(72)
        x = il + dp(34) + art + px(28)
        st["lyr_rect"] = (x, top_pad + max(0, area - art) // 2, max(dp(120), int(w) - x - ir - dp(34)), art)
        root, sv = st["root"], self.lyr_sv
        at, mine = int(root.indexOfChild(sv)), int(root.indexOfChild(side))
        if 0 <= at < mine:  # the full-width column must not sit over the lyrics
            lp_side = side.getLayoutParams()
            root.removeView(side)
            root.addView(side, at, lp_side)
        st["top"], st["dock"], st["dock_on"] = top, dock, True
        return art

    def _lyr_full_align(self, st, edge):
        """Landscape: everything lines up on the same left and right edges (the progress bar's)."""
        dp, LP = self.dp, self.LP
        with tolerated():  # landscape sits tighter under the seek bar
            st["ctl"].setPadding(0, self.dp(4 if int(st["w"]) > int(st["h"]) else 16), 0, 0)
        with tolerated():  # shuffle / repeat: their icons sit on the bar's ends, not 16dp inside
            ctl = st["ctl"]
            n = int(ctl.getChildCount())
            for idx in (0, n - 1):
                c = ctl.getChildAt(idx)
                lp = c.getLayoutParams()
                m = -dp(16) if edge else 0
                lp.setMargins(m if idx == 0 else 0, 0, m if idx != 0 else 0, 0)
                c.setLayoutParams(lp)
        with tolerated():  # the pill spans the full width, its buttons evenly spread
            row = st["arow"]
            for i in range(int(row.getChildCount())):
                lp = LP(0, dp(52), 1.0) if edge else LP(-2, dp(52))
                lp.setMargins(dp(1), 0, dp(1), 0)
                row.getChildAt(i).setLayoutParams(lp)
        with tolerated():  # the queue header reads from the left, like the title under it
            hc = st["hcol"]
            hc.setGravity(3 if edge else 17)
            for i in range(int(hc.getChildCount())):
                hc.getChildAt(i).setGravity(3 if edge else 17)

    def _lyr_full_arrange(self, force=False):
        st = self._lyr_full
        if st:
            root = st.get("root")
            w, h = (int(root.getWidth()), int(root.getHeight())) if root is not None else (0, 0)
            changed = force or (w > 0 and (w, h, st["page"]) != st.get("laid"))
            if changed:
                with tolerated():  # before the views move, while the last frame can still be read
                    self._motion_freeze(st)
        self._lyr_full_arrange_views(force)
        st = self._lyr_full
        if st:
            with tolerated():
                self._motion_reattach(st)  # moving the cover between containers must not restart its video
            if changed and st.get("mv_want") is not None and not st.get("leaving"):
                self._motion_tick(st)  # move / drop the video now, not on a later tick

    def _lyr_full_turned(self, st):
        """The screen rotated: lay out on the next frame and fade the new layout in."""
        root, laid = st["root"], st.get("laid")
        w, h = int(root.getWidth()), int(root.getHeight())
        if self._lyr_full is not st or not laid or w <= 0 or (w > h) == (laid[0] > laid[1]):
            return

        def turn():
            if self._lyr_full is not st:
                return
            self._lyr_full_arrange()
            views = [st["head"], st["foot"], st["side"], st["pcol"]]
            if st["page"] == "lyrics":
                views.append(self.lyr_sv)
            for v in views:
                v.animate().cancel()
                v.setAlpha(0.0)
                v.animate().alpha(1.0).setStartDelay(0).setDuration(280).start()
        self.handler.post(self.Run(turn))

    def _lyr_full_arrange_views(self, force=False):
        st = self._lyr_full
        if not st:
            return
        root = st["root"]
        w, h = int(root.getWidth()), int(root.getHeight())
        if w <= 0 or h <= 0:
            w, h = st["w"], st["h"]
        if not force and (w, h, st["page"]) == st.get("laid"):
            return
        st["laid"], st["w"], st["h"] = (w, h, st["page"]), w, h
        self.handler.postDelayed(self.Run(self._lyr_full_recenter), 150)  # message / loader follow the lyrics area
        with tolerated():
            self._lyr_full_ui_reset(st)
        dp, LP, put = self.dp, self.LP, self._lyr_full_put
        FLP = _cls("android.widget.FrameLayout$LayoutParams")
        head, foot, side, pcol, hcol = st["head"], st["foot"], st["side"], st["pcol"], st["hcol"]
        sv, page = self.lyr_sv, st["page"]
        land, big, sbh = w > h, st["page"] == "player", st.get("sbh", 0)
        for box in (head, foot, side, pcol):
            box.removeAllViews()
        self._lyr_full_ctl_restore(st)
        st["dock_on"] = False
        grip = LP(-1, dp(28))
        grip.setMargins(0, dp(12), 0, 0)

        def fill_trow(with_art, asz=None):  # title / artist + like, with the small cover at its start on the lyrics page
            tr = st["trow"]
            tr.removeAllViews()
            if with_art:
                asz = asz or dp(48)
                a = LP(asz, asz)
                a.setMargins(0, 0, dp(12), 0)
                put(tr, st["art_box"], a)
            put(tr, st["col"], LP(0, -2, 1.0))
            put(tr, st["like"], LP(dp(44), dp(44)))
            if st.get("song") is not None:  # the song menu sits right beside the heart
                put(tr, st["song"], LP(dp(44), dp(44)))

        def fill_actions(sz, with_search):  # search + menu in one container
            ab = st["actions"]
            ab.removeAllViews()
            st["search"].setVisibility(0 if with_search else 8)
            ab.setVisibility(0 if with_search else 4)  # the player page has no top-right menu: its options live in the pill
            if with_search:
                put(ab, st["search"], LP(sz, sz))
            put(ab, st["menu"], LP(sz, sz))
        if land:  # cover beside the track info (lyrics take that spot in lyrics view), bar, controls docked left
            art = self._lyr_full_dock(st, w, h, sbh)
            for v in (head, foot, pcol):
                v.setVisibility(8)
            side.setVisibility(0)
            fill_actions(dp(40), not big)
            if not big:  # lyrics search + menu, top right
                mx = FLP(-2, -2, 53)
                mx.setMargins(0, st["lyr_rect"][1] - dp(8), dp(22), 0)
                put(root, st["actions"], mx)
            st["art_px"] = art
            _QueueEditorLyricsFull._last_art_px = art
            pad, fade = (0, dp(6), 0, dp(6)), dp(36)

            def mk():
                x, y, lw, lh = st["lyr_rect"]
                lp = FLP(lw, lh, 51)
                lp.setMargins(x, y, 0, 0)
                return lp
        else:
            self._lyr_full_align(st, False)
            side.setVisibility(8)
            head.setVisibility(0)
            foot.setVisibility(0)
            pcol.setLayoutParams(FLP(-1, -1))
            put(head, self._lyr_full_gap(), LP(dp(44), dp(44)))  # no minimize button: swipe down / up or tap the queue title
            if big:  # the queue header on top, artwork in the middle
                art = max(dp(96), min(w - dp(64), int(h * 0.42)))
                put(head, hcol, LP(0, -2, 1.0))
                hcol.setVisibility(0)
                pcol.setPadding(0, sbh + dp(64), 0, dp(344))  # clear of the title row above the controls
                pcol.setVisibility(0)
                put(pcol, st["art_box"], LP(art, art))
            else:  # lyrics: small cover and title in the top bar
                art = dp(48)
                hcol.setVisibility(8)
                pcol.setVisibility(8)
                put(head, self._lyr_full_gap(), LP(0, 1, 1.0))
            fill_actions(dp(44), not big)
            put(head, st["actions"], LP(-2, dp(44)))
            fill_trow(not big)
            put(foot, st["trow"], LP(-1, -2))
            put(foot, st["seek"], LP(-1, -2))
            put(foot, st["ctl"], LP(-1, -2))
            put(foot, st["grip"], grip)
            if st.get("arow") is not None:
                put(foot, st["arow"], self._sk_arow_lp())
            st["art_px"] = art
            if big:
                _QueueEditorLyricsFull._last_art_px = art
            pad, fade = (0, sbh + dp(76), 0, dp(380)), dp(120)
            mk = lambda: FLP(-1, -1)
        st["pad_b"] = pad[3]
        rad = dp(26) if land else (dp(22) if art > dp(120) else dp(11))
        with tolerated():  # the landscape card lifts further off the backdrop
            st["art_box"].setElevation(float(dp(18 if land else 6)))
        st["radius"] = rad
        self._lyr_full_set_radius(st, rad)
        mid = land or big
        alp = self.LP(-2, -2)  # only as wide as the name, so only the name is tappable
        alp.topMargin = dp(4) if land else 0
        st["artist"].setLayoutParams(alp)
        for k in ("title", "artist"):
            st[k].setGravity(8388611)
        st["title"].setTextSize((26.0 if land else 22.0) if big else 17.0)
        st["artist"].setTextSize((16.0 if land else 15.0) if big else 13.0)
        if land:
            z = st["zoom"]
            st["title"].setTextSize(float(36 * z))
            st["artist"].setTextSize(float(20 * z))
        sv.setLayoutParams(mk())
        sv.setPadding(*pad)
        with tolerated():
            sv.setClipToPadding(True)  # the fade sits at the padding edge, so clip there too
            sv.setFadingEdgeLength(fade)
        sv.setVisibility(0 if page == "lyrics" else 4)
        self.handler.postDelayed(self.Run(self._lyr_full_hq), 520)
        with tolerated():
            self._lyr_full_glitter_build()
        _fx.rebuild_later(self)
        self.handler.postDelayed(self.Run(self._lyr_full_recenter), 220)

    # ---------- gestures: down = close, cover: tap = lyrics, left / right = prev / next ----------
    @staticmethod
    def _lyr_full_velocity(pts):
        """px per ms over roughly the last 90 ms of a touch."""
        if len(pts) < 2:
            return 0.0, 0.0
        t1, x1, y1 = pts[-1]
        t0, x0, y0 = pts[0]
        for p in pts:
            if t1 - p[0] <= 90.0:
                t0, x0, y0 = p
                break
        dt = max(1.0, t1 - t0)
        return (x1 - x0) / dt, (y1 - y0) / dt

    def _lyr_full_swipe(self, v, tap=None, cover=False):
        slop = float(int(_cls("android.view.ViewConfiguration").get(self.act).getScaledTouchSlop()))
        s = {"x": 0.0, "y": 0.0, "moved": False, "mode": None, "pts": []}

        def touch(vv, e):
            st = self._lyr_full
            if not st:
                return True
            a = int(e.getActionMasked())
            x, y = float(e.getRawX()), float(e.getRawY())
            if a == 0:
                s.update(x=x, y=y, hidden=bool(st.get("ui_hidden")), moved=False, mode=None, pts=[(float(e.getEventTime()), x, y)])
                if self._lyr_full_sys_zone(x, y):
                    s["mode"] = "system"  # a navigation / notification gesture: leave it to Android
                elif cover:
                    if st.get("swipe_busy"):
                        s["mode"] = "busy"  # the last swipe is still settling
                    else:
                        self._lyr_full_cover_grab(st)
                return True
            dx, dy = x - s["x"], y - s["y"]
            s["pts"] = (s["pts"] + [(float(e.getEventTime()), x, y)])[-6:]
            if abs(dx) > slop or abs(dy) > slop:
                s["moved"] = True
            mode = s["mode"]
            if a == 2:
                if mode is None:
                    if dy > slop * 2 and dy > abs(dx):
                        s["mode"] = "down"
                        self._lyr_full_close_begin(st)
                    elif -dy > slop * 2 and -dy > abs(dx):
                        s["mode"] = "up"
                    elif cover and (st["page"] == "player" or st.get("dock_on")) and abs(dx) > slop * 1.5 and abs(dx) > abs(dy):
                        s["mode"] = "side"
                        self._lyr_full_peek_begin(st)
                        self._lyr_full_layers(st, 2)  # cached textures while they move and fade
                    mode = s["mode"]
                st["dragging"] = mode is not None  # hold back background refreshes meanwhile
                if mode == "down":
                    self._lyr_full_close_drag(st, dy)
                elif mode == "side":
                    self._lyr_full_cover_drag(st, dx)
            elif a in (1, 3):
                st["dragging"] = False
                vx, vy = self._lyr_full_velocity(s["pts"])
                if mode == "down":
                    self._lyr_full_close_end(st, dy, vy, a == 3)
                elif mode == "up":
                    if a == 1 and (-dy > self.dp(56) or vy < -0.5):
                        self._lyr_full_queue(st)
                elif mode == "side":
                    self._lyr_full_cover_end(st, dx, vx, a == 3)
                elif a == 1 and not s["moved"] and mode is None:
                    self._lyr_full_poke()  # only a tap wakes the controls, never a swipe
                    if tap is not None and not (cover and s.get("hidden")):
                        tap()  # on the cover, the first tap of an idle page only shows the controls
            return True

        v.setOnTouchListener(self.Touch(touch))

    def _lyr_full_layers(self, st, kind):
        pk = st.get("peek") or {}
        for v in (st.get("art_box"), st.get("col"), pk.get("box"), pk.get("col")):
            if v is not None:
                with tolerated():
                    v.setLayerType(kind, None)

    def _lyr_full_reach(self, st):
        """Landscape: the cover is nowhere near a screen edge, so it travels a short way and fades."""
        return float(st["art_box"].getWidth()) * 0.4

    def _lyr_full_header_icon(self, st):
        """Let the queue header's own builder draw into this page's views."""
        keep = (self.hdr_avatar_box, self.hdr_type, self._hdr_key)
        self.hdr_avatar_box, self.hdr_type, self._hdr_key = st["hav"], st["htype"], None
        try:
            self._update_hdr_decor(True)
        finally:
            self.hdr_avatar_box, self.hdr_type, self._hdr_key = keep

    @staticmethod
    def _window_raise(dlg):
        """Move a showing dialog above the others without dismissing it."""
        w = dlg.getWindow()
        decor, wm = w.getDecorView(), w.getWindowManager()
        wm.removeViewImmediate(decor)
        wm.addView(decor, w.getAttributes())

    def _lyr_full_artist(self, st):
        """The playing track's artist page, in the library inside the sheet."""
        _mc, pm = self._mini_playing()
        name = str(self._author_of(pm) or "").strip() if pm is not None else ""
        if not name:
            self.p._bulletin(strings("no_artist_is_available_for_this"), error=True)
            return
        if st.get("leaving") or self.__dict__.get("_over_full"):
            return
        self._lyr_full_queue(st, show_queue=False)
        self.p._view_artist_in_library(name, pm)

    def _lyr_full_queue(self, st, show_queue=True):
        """The queue sheet, over the Fullscreen page."""
        if st.get("leaving") or self.__dict__.get("_over_full"):
            return
        if self.tabmode:  # the tab's editor is not a sheet
            if show_queue:
                self.p._sheet_over_tab(self)  # a real queue sheet, on top of the page
            else:
                self._lyr_full_leave(st)  # artist page: it opens in the tab's library
            return
        if show_queue and self.tab != "queue":
            with tolerated():
                self._set_tab("queue")
        w = self.dialog.getWindow()
        decor = w.getDecorView()
        self.__dict__.pop("_parked", None)
        w.addFlags(2)  # FLAG_DIM_BEHIND
        w.setDimAmount(0.5)
        decor.setAlpha(1.0)  # it may be the hidden editor behind a player bar opening
        with tolerated():
            self._window_raise(self.dialog)  # it was put away under the page
        self._over_full = True
        self.dialog.show()  # a hidden dialog only becomes visible again
        decor.setVisibility(0)
        decor.setTranslationY(_f(st["h"] * 0.5))
        decor.animate().translationY(_f(0.0)).setDuration(260).setInterpolator(self._lyr_ease()).start()
        if show_queue:
            self.handler.postDelayed(self.Run(self._scroll_to_playing), 90)

    def _lyr_full_park(self):
        """Put the sheet away while the Fullscreen page is up. A hidden window draws nothing and can't
        take touches, yet still counts as showing, so the page's progress and lyrics ticks keep running."""
        if self.tabmode or self.__dict__.get("_over_full") or not self.dialog.isShowing():
            return
        self.dialog.hide()
        self._parked = True

    def _lyr_full_queue_closed(self):
        """The sheet was closed over the page, but the page borrows from its editor: keep it, hidden."""
        if not self._lyr_full:
            return
        self._closing = False
        w = self.dialog.getWindow()
        w.setDimAmount(0.0)
        w.setWindowAnimations(0)
        self.dialog.show()
        self.dialog.hide()  # same frame: nothing is drawn, and nothing sits over the page
        self._parked = True
        with tolerated():
            self._set_h(self.h_min)

    def _lyr_full_unpark(self):
        """The page is closing: the sheet was put away when it opened, so close it for real."""
        if not self.__dict__.pop("_parked", False):
            return
        w = self.dialog.getWindow()
        self.dialog.dismiss()
        decor = w.getDecorView()  # off screen now: undo the hiding, a kept editor must come back visible
        decor.setVisibility(0)
        decor.setAlpha(1.0)
        w.setDimAmount(0.6)

    # drag down: the whole page follows the thumb, then leaves or springs back
    def _lyr_full_close_begin(self, st):
        if st.get("leaving"):
            return
        root = st["root"]
        root.animate().cancel()
        root.setPivotX(_f(st["w"] / 2.0))
        root.setPivotY(_f(st["h"] / 2.0))
        with tolerated():  # let the app show through underneath while the page slides away
            st["dlg"].getWindow().setBackgroundDrawable(
                _cls("android.graphics.drawable.ColorDrawable")(0))

    # pulled in from the player bar: the page follows the finger, then settles open or slides back out
    def _lyr_full_open_drag(self, sgn, dist):
        st = self._lyr_full
        if not st or not st.get("drag_open"):
            return
        h = float(max(1, st["h"]))
        dist = max(0.0, min(h, dist))
        root = st["root"]
        root.setTranslationY(_f(-sgn * h + sgn * dist))

    def _lyr_full_open_end(self, sgn, dist, v):
        st = self._lyr_full
        if not st or not st.pop("drag_open", None):
            return
        root, h = st["root"], float(max(1, st["h"]))
        root.animate().cancel()
        # a short thumb pull or a light flick is enough; flicking back cancels
        if v > -0.3 and (dist > self.dp(56) or (v > 0.3 and dist > self.dp(8))):
            def settled():
                self._lyr_full_settled(st)
            self.handler.postDelayed(self.Run(settled), 420)  # a cancelled animation skips its end action
            root.animate().translationY(_f(0.0)).setStartDelay(0)\
                .setDuration(340).setInterpolator(_cls("android.view.animation.DecelerateInterpolator")(_f(1.8)))\
                .withEndAction(self.Run(settled)).start()
            return
        def leave():
            with tolerated():
                st["dlg"].dismiss()
        st["leaving"] = True
        self.handler.postDelayed(self.Run(leave), 400)
        root.animate().translationY(_f(-sgn * h)).setStartDelay(0)\
            .setDuration(220).setInterpolator(_cls("android.view.animation.AccelerateInterpolator")(_f(1.4)))\
            .withEndAction(self.Run(leave)).start()

    def _lyr_full_settled(self, st):
        """The page has fully arrived: opaque window again, and now the bars may hide."""
        if self._lyr_full is not st or st.get("leaving"):
            return
        with tolerated():
            st["dlg"].getWindow().setBackgroundDrawable(
                _cls("android.graphics.drawable.ColorDrawable")(st["win_bg"]))
        if not st.get("landed"):
            st["landed"] = True
            self._lyr_full_bars_apply()
        with tolerated():
            self._lyr_full_park()  # the page covers everything now: dismiss the sheet behind it

    def _lyr_full_leave(self, st):
        """Back key / header tap: slide the page down, then dismiss."""
        if st.get("leaving"):
            return
        self._lyr_full_close_begin(st)
        self._lyr_full_close_end(st, float(st["h"]), 0.0, False)

    def _lyr_full_close_drag(self, st, dy, up=False):
        if st.get("leaving"):
            return
        dy = min(0.0, dy) if up else max(0.0, dy)  # it only follows the thumb in the direction it started
        root = st["root"]
        root.setTranslationY(_f(dy))

    def _lyr_full_close_end(self, st, dy, vy, cancelled, up=False):
        if st.get("leaving"):
            return
        root = st["root"]
        if up:  # same rules, mirrored: measure everything as "distance / speed towards the top"
            dy, vy = -dy, -vy
        if not cancelled and (dy > self.dp(130) or (vy > 1.1 and dy > self.dp(30))):
            def leave():
                with tolerated():
                    st["dlg"].dismiss()
            st["leaving"] = True
            # a cancelled animation skips its end action, so dismiss on a timer as well
            self.handler.postDelayed(self.Run(leave), 450)
            root.animate().translationY(_f(-st["h"] if up else st["h"]))\
                .setStartDelay(0).setDuration(230)\
                .setInterpolator(_cls("android.view.animation.AccelerateInterpolator")(_f(1.4)))\
                .withEndAction(self.Run(leave)).start()
            return
        with tolerated():
            st["dlg"].getWindow().setBackgroundDrawable(
                _cls("android.graphics.drawable.ColorDrawable")(st["win_bg"]))
        root.animate().translationY(_f(0.0)).setStartDelay(0)\
            .setDuration(420)\
            .setInterpolator(_cls("android.view.animation.OvershootInterpolator")(_f(0.9))).start()

    # swipe on the cover: it follows the thumb, tilts a little, then flies off (next / previous) or springs back
    def _lyr_full_cover_neutral(self, st):
        box, col = st["art_box"], st["col"]
        self._lyr_full_layers(st, 0)
        for v in (box, col):
            v.animate().cancel()
        box.setTranslationX(_f(0.0))
        box.setRotation(_f(0.0))
        box.setScaleX(_f(1.0))
        box.setScaleY(_f(1.0))
        box.setAlpha(_f(1.0))
        col.setTranslationX(_f(0.0))
        col.setAlpha(_f(1.0))

    def _lyr_full_cover_grab(self, st):
        fly = st.get("fly")
        running = False
        with tolerated():
            running = fly is not None and bool(fly.isRunning())
        if running:
            self._lyr_full_stop_fly(st)
            self._lyr_full_set_radius(st, st.get("radius", self.dp(11)))
        self._lyr_full_peek_hide(st)
        if st.pop("swipe_in", None) is not None:
            self._lyr_full_cover_neutral(st)
        box = st["art_box"]
        box.animate().cancel()
        st["col"].animate().cancel()
        box.setPivotX(_f(box.getWidth() / 2.0))
        box.setPivotY(_f(box.getHeight() / 2.0))

    # ----- the neighbouring track peeks in from the side while the thumb drags -----
    def _lyr_full_peek_build(self, st):
        if st.get("peek") is not None:
            return
        act, dp = self.act, self.dp
        FL, LL = _cls("android.widget.FrameLayout"), _cls("android.widget.LinearLayout")
        FLP = _cls("android.widget.FrameLayout$LayoutParams")
        GD = _cls("android.graphics.drawable.GradientDrawable")
        box = FL(act)
        bg = GD()
        bg.setCornerRadius(float(dp(11)))
        bg.setColor(self._lyr_argb(_rgba(_mix(self.c_bg, self.c_text, 0.16), 0xFF)))
        box.setBackground(bg)
        box.setClipToOutline(True)
        box.setElevation(float(dp(6)))
        biv = find_class("org.telegram.ui.Components.BackupImageView")(act)
        biv.setRoundRadius(dp(11))
        box.addView(self._lyr_full_placeholder(), FLP(-1, -1))
        box.addView(biv, FLP(-1, -1))
        col = LL(act)
        col.setOrientation(1)
        t1 = self._text("", 17, self.c_text, bold=True, single=True)
        t2 = self._text("", 13, self.c_sub, single=True)
        col.addView(t1, self.LP(-1, -2))
        col.addView(t2, self.LP(-1, -2))
        for v in (box, col):
            v.setVisibility(4)
        root = st["root"]
        idx = int(root.indexOfChild(st["pcol"])) + 1
        root.addView(box, idx, FLP(dp(10), dp(10)))
        root.addView(col, idx + 1, FLP(dp(10), dp(10)))
        st["peek"] = {"box": box, "bg": bg, "biv": biv, "col": col, "t1": t1, "t2": t2}

    def _lyr_full_peek_begin(self, st):
        """Measure where the cover and the title block sit, so the neighbour can line up with them."""
        with tolerated():
            self._lyr_full_peek_build(st)
            pk = st["peek"]
            box, col = st["art_box"], st["col"]
            rl, bl, cl = jarray(jint)(2), jarray(jint)(2), jarray(jint)(2)
            st["root"].getLocationInWindow(rl)
            box.getLocationInWindow(bl)
            col.getLocationInWindow(cl)
            bw, bh = int(box.getWidth()), int(box.getHeight())
            cw, ch = int(col.getWidth()), int(col.getHeight())
            for v, w_, h_ in ((pk["box"], bw, bh), (pk["col"], cw, ch)):
                lp = v.getLayoutParams()
                lp.width, lp.height = w_, h_
                v.setLayoutParams(lp)
                v.setPivotX(_f(w_ / 2.0))
                v.setPivotY(_f(h_ / 2.0))
            r = float(st.get("radius", self.dp(11)))
            pk["box"].setElevation(_f(float(box.getElevation())))
            pk["bg"].setCornerRadius(_f(r))
            pk["biv"].setRoundRadius(int(r))
            for dst, src in ((pk["t1"], st["title"]), (pk["t2"], st["artist"])):
                dst.setTextSize(0, _f(float(src.getTextSize())))
                dst.setTypeface(src.getTypeface())
                dst.setTextColor(int(src.getCurrentTextColor()))
                dst.setGravity(int(src.getGravity()))
            st["pr"] = (int(bl[0]) - int(rl[0]), int(bl[1]) - int(rl[1]), bw,
                        int(cl[0]) - int(rl[0]), int(cl[1]) - int(rl[1]))
            st["peek_d"] = 0
            st["peek_m"] = None

    def _lyr_full_peek_span(self, st):
        return float(st["pr"][2] + self.dp(36))

    def _lyr_full_peek_load(self, st, d):
        """The track that a drag towards d (d < 0: left) brings in."""
        pk = st["peek"]
        st["peek_d"] = d
        m = self._lyr_full_neighbor(-d)
        st["peek_m"] = m
        if m is None:
            return
        key = self._key(m)
        b = self._lyr_full_cover_for(m, key)
        biv = pk["biv"]
        with tolerated():  # the last drag's picture is the playing song by now: never show it as the next one
            biv.getImageReceiver().clearImage()
            biv.setImageDrawable(_cls("android.graphics.drawable.ColorDrawable")(0))
        if b is not None:
            biv.setImageBitmap(b)
        else:
            def late(bmp, key=key, biv=biv):  # decoded while the thumb is still dragging
                with tolerated():
                    pm_ = st.get("peek_m")
                    if bmp is not None and pm_ is not None and self._key(pm_) == key and not bmp.isRecycled():
                        biv.setImageBitmap(bmp)
            got = False
            with tolerated():
                got = self._lyr_full_hq_get(m, key, int(st.get("art_px", 0)) or 512, late)
            with tolerated():  # Telegram thumbnail / artwork url (same filter as the page: lands without a reload)
                self._load_cover(biv, m, 0, self._lyr_full_flt(st), True)
        pk["t1"].setText(self._title_of(m))
        pk["t2"].setText(self._author_of(m))

    def _lyr_full_cover_drag(self, st, dx):
        with tolerated():
            self._lyr_full_cover_drag_impl(st, dx)

    def _lyr_full_cover_drag_impl(self, st, dx):
        box, col = st["art_box"], st["col"]
        pk, pr = st.get("peek"), st.get("pr")
        span = self._lyr_full_peek_span(st) if pr else float(max(1, st["w"]))
        q = min(1.0, abs(dx) / span)
        p = max(-1.0, min(1.0, dx / span))
        dock = bool(st.get("dock_on"))
        reach = self._lyr_full_reach(st) if dock else 0.0
        box.setTranslationX(_f(p * reach if dock else dx))
        box.setRotation(_f(p * 9.0))
        k = 1.0 - 0.06 * q
        box.setScaleX(_f(k))
        box.setScaleY(_f(k))
        box.setAlpha(_f(1.0 - q if dock else 1.0 - 0.45 * q))
        col.setTranslationX(_f(p * reach * 0.5 if dock else dx))
        col.setAlpha(_f(max(0.0, 1.0 - 2.0 * q) if dock else 1.0 - 0.9 * q))
        if pk is None or not pr:
            return
        d = -1 if dx < 0 else 1
        if st.get("peek_d") != d:
            self._lyr_full_peek_load(st, d)
        if st.get("peek_m") is None:
            for v in (pk["box"], pk["col"]):
                v.setVisibility(4)
            return
        off = -d * span
        bx, by, bw, cx, cy = pr
        pb, pc = pk["box"], pk["col"]
        pb.setVisibility(0)
        pc.setVisibility(int(col.getVisibility()))  # hidden where the lyrics stand in for the title
        shift = -d * reach * (1.0 - q) if dock else dx + off
        pb.setTranslationX(_f(bx + shift))
        pb.setTranslationY(_f(by))
        pb.setRotation(_f(p * 9.0))
        pk_scale = 0.94 + 0.06 * q
        pb.setScaleX(_f(pk_scale))
        pb.setScaleY(_f(pk_scale))
        pb.setAlpha(_f(q if dock else 0.5 + 0.5 * q))
        pc.setTranslationX(_f(cx + (shift * 0.5 if dock else shift)))
        pc.setTranslationY(_f(cy))
        pc.setAlpha(_f(max(0.0, 2.0 * q - 1.0) if dock else 0.1 + 0.9 * q))

    def _lyr_full_peek_hide(self, st):
        pk = st.get("peek")
        if pk is None:
            return
        for v in (pk["box"], pk["col"]):
            with tolerated():
                v.animate().cancel()
                v.setVisibility(4)

    def _lyr_full_cover_end(self, st, dx, vx, cancelled):
        box, col = st["art_box"], st["col"]
        pk, pr = st.get("peek"), st.get("pr")
        span = self._lyr_full_peek_span(st) if pr else float(max(1, st["w"]))
        against = abs(vx) > 0.5 and vx * dx < 0  # flicked back the way it came
        go = (not cancelled and not against
              and (abs(dx) > span * 0.3 or (abs(vx) > 0.6 and abs(dx) > self.dp(24))))
        d = -1 if dx < 0 else 1  # d < 0: swiped left = next track
        have_peek = bool(pk is not None and pr and st.get("peek_d") == d and st.get("peek_m") is not None)
        Over = _cls("android.view.animation.OvershootInterpolator")
        Dec = _cls("android.view.animation.DecelerateInterpolator")
        d9 = d * 9.0
        dock = bool(st.get("dock_on"))
        reach = self._lyr_full_reach(st) if dock else 0.0
        if go and have_peek:
            m = st["peek_m"]
            bx, by, bw, cx, cy = pr
            st["swipe_busy"] = True
            box.animate().translationX(_f(d * (reach if dock else span))).rotation(_f(d9)).alpha(_f(0.0)).scaleX(_f(0.94))\
                .scaleY(_f(0.94)).setStartDelay(0).setDuration(260).setInterpolator(Dec()).start()
            col.animate().translationX(_f(d * (reach * 0.5 if dock else span))).alpha(_f(0.0)).setStartDelay(0)\
                .setDuration(160 if dock else 260).start()
            pk["col"].animate().translationX(_f(cx)).alpha(_f(1.0)).setStartDelay(80 if dock else 0)\
                .setDuration(220 if dock else 300).setInterpolator(Dec()).start()
            done = []
            # fetch the covers beyond the incoming track now, not after it settles
            self.handler.postDelayed(self.Run(lambda: self._lyr_full_prefetch(st, base=m)), 60)

            # switching the player blocks the UI thread, so it waits until the covers have landed
            def switch():
                self._lyr_full_skip(-d, False, True)
                st["swipe_busy"] = False

            def land():
                if done:
                    return
                done.append(True)
                self._lyr_full_peek_land(st, m)
                st["swipe_busy"] = True
                self.handler.postDelayed(self.Run(switch), 32)

            pk["box"].animate().translationX(_f(bx)).rotation(_f(0.0)).scaleX(_f(1.0)).scaleY(_f(1.0))\
                .alpha(_f(1.0)).setStartDelay(0).setDuration(300).setInterpolator(Dec() if dock else Over(_f(1.1)))\
                .withEndAction(self.Run(land)).start()
            self.handler.postDelayed(self.Run(land), 400)  # a cancelled animation skips its end action
            return
        if go:  # nothing to peek at (single track?): fly out and bounce the cover back in
            w = float(max(1, st["w"]))
            box.animate().translationX(_f(d * (reach if dock else w * 1.05))).rotation(_f(d * 14.0)).alpha(_f(0.0))\
                .scaleX(_f(0.9)).scaleY(_f(0.9)).setStartDelay(0).setDuration(190)\
                .setInterpolator(_cls("android.view.animation.AccelerateInterpolator")(_f(1.2)))\
                .withEndAction(self.Run(lambda: self._lyr_full_cover_commit(st, d))).start()
            col.animate().translationX(_f(d * w * 0.2)).alpha(_f(0.0)).setStartDelay(0).setDuration(190).start()
            return
        box.animate().translationX(_f(0.0)).rotation(_f(0.0)).scaleX(_f(1.0)).scaleY(_f(1.0)).alpha(_f(1.0))\
            .setStartDelay(0).setDuration(420).setInterpolator(Over(_f(2.2))).start()
        col.animate().translationX(_f(0.0)).alpha(_f(1.0)).setStartDelay(0).setDuration(320).start()

        def unlayer():
            if not st.get("dragging") and not st.get("swipe_busy"):
                self._lyr_full_layers(st, 0)
        self.handler.postDelayed(self.Run(unlayer), 450)
        if pk is not None and pr and st.get("peek_m") is not None:
            sd = st.get("peek_d") or d
            pk["box"].animate().translationX(_f(pr[0] - sd * (reach if dock else span))).alpha(_f(0.0)).setStartDelay(0)\
                .setDuration(260).withEndAction(self.Run(lambda: self._lyr_full_peek_hide(st))).start()
            pk["col"].animate().translationX(_f(pr[3] - sd * (reach * 0.5 if dock else span))).alpha(_f(0.0)).setStartDelay(0)\
                .setDuration(260).start()

    def _lyr_full_art_fade(self, st, key):
        """A new track's picture fades in instead of popping."""
        biv = st.get("cover")
        if biv is None or st.get("faded") == key:
            return
        st["faded"] = key
        biv.animate().cancel()
        biv.setAlpha(_f(0.2))
        biv.animate().alpha(1.0).setDuration(260).start()

    def _lyr_full_peek_land(self, st, m):
        """The neighbour has settled where the cover was: make the real views show it, drop the overlay."""
        if self._lyr_full is not st:
            return
        with tolerated():
            key, bmp = self._key(m), None
            with tolerated():
                bmp = self._lyr_full_cover_for(m, key)
                if bmp is None:  # it slid in from Telegram's cache: keep our own copy of that picture
                    got = self._lyr_full_bitmap_of(st["peek"]["biv"])
                    if got is not None and not got.isRecycled():
                        bmp = got.copy(_cls("android.graphics.Bitmap$Config").ARGB_8888, False)
            if bmp is not None:
                st["faded"] = key
            self._lyr_full_preview(st, m)
            if bmp is not None and st.get("cover") is not None:
                st["cover"].setImageBitmap(bmp)
                st["art_copy"], st["art_key"], st["art_rank"] = bmp, key, 3
                st["glyph"].setVisibility(8)
            self._lyr_full_cover_neutral(st)
        self._lyr_full_peek_hide(st)
        st["swipe_busy"] = False
        self._lyr_full_prefetch_later(st, 450)

    def _lyr_full_cover_commit(self, st, d):
        if self._lyr_full is not st:
            return
        box, col = st["art_box"], st["col"]
        w = float(max(1, st["w"]))
        st["swipe_in"] = d
        # park the incoming cover on the far side; it bounces in once the new track's art is there
        box.setTranslationX(_f(-d * (self._lyr_full_reach(st) if st.get("dock_on") else w * 0.6)))
        box.setRotation(_f(-d * 8.0))
        box.setScaleX(_f(0.92))
        box.setScaleY(_f(0.92))
        box.setAlpha(_f(0.0))
        col.setTranslationX(_f(-d * w * 0.12))
        col.setAlpha(_f(0.0))
        self._lyr_full_skip(-d, True, True)
        self.handler.postDelayed(self.Run(lambda: self._lyr_full_swipe_in(st)), 700)

    def _lyr_full_swipe_in(self, st):
        if self._lyr_full is not st or st.pop("swipe_in", None) is None:
            return
        box, col = st["art_box"], st["col"]
        bounce = _cls("android.view.animation.OvershootInterpolator")(_f(1.25))
        box.animate().translationX(_f(0.0)).rotation(_f(0.0)).scaleX(_f(1.0)).scaleY(_f(1.0)).alpha(_f(1.0))\
            .setStartDelay(0).setDuration(480).setInterpolator(bounce).start()
        col.animate().translationX(_f(0.0)).alpha(_f(1.0)).setStartDelay(60).setDuration(380)\
            .setInterpolator(self._lyr_ease()).start()

    def _lyr_full_build_grip(self, st):
        """The gap above the action pill."""
        st["grip"] = _cls("android.widget.FrameLayout")(self.act)


    # ---------- pages: player / lyrics, with the cover flying between them ----------
    def _lyr_full_gap(self):
        return _cls("android.view.View")(self.act)

    def _lyr_full_toggle_lyrics(self):
        st = self._lyr_full
        if st:
            self._lyr_full_page("player" if st["page"] == "lyrics" else "lyrics")

    def _lyr_full_art_rect(self, st):
        box = st["art_box"]
        loc = jarray(jint)(2)
        box.getLocationInWindow(loc)
        scale = float(box.getScaleX())
        radius = st.get("radius_now") or st.get("radius", self.dp(11))
        return float(loc[0]), float(loc[1]), float(box.getWidth()) * scale, float(radius)

    def _lyr_full_set_radius(self, st, r):
        with tolerated():
            st["cbg"].setCornerRadius(_f(r))
        with tolerated():
            st["cover"].setRoundRadius(int(r))
        with tolerated():
            st["art_box"].invalidateOutline()

    def _lyr_full_stop_fly(self, st):
        an = st.pop("fly", None)
        if an is not None:
            with tolerated():
                an.cancel()
        box = st["art_box"]
        box.setTranslationX(0.0)
        box.setTranslationY(0.0)
        box.setScaleX(1.0)
        box.setScaleY(1.0)
        st["radius_now"] = None

    def _lyr_full_fly(self, st, old):
        """Animate the cover from its old rectangle to wherever the new layout puts it."""
        root, box = st["root"], st["art_box"]
        x0, y0, w0, r0 = old
        holder = []

        def pre_draw():
            with tolerated():
                root.getViewTreeObserver().removeOnPreDrawListener(holder[0])
            if self._lyr_full is not st or int(box.getWidth()) <= 0:
                return True
            loc = jarray(jint)(2)
            box.getLocationInWindow(loc)
            dx, dy = x0 - loc[0], y0 - loc[1]
            s0 = w0 / float(box.getWidth())
            r1 = float(st.get("radius", self.dp(11)))
            box.setPivotX(0.0)
            box.setPivotY(0.0)

            def step(f):
                s = s0 + (1.0 - s0) * f
                box.setTranslationX(_f(dx * (1.0 - f)))
                box.setTranslationY(_f(dy * (1.0 - f)))
                box.setScaleX(_f(s))
                box.setScaleY(_f(s))
                shown = r0 + (r1 - r0) * f
                st["radius_now"] = shown if f < 1.0 else None
                self._lyr_full_set_radius(st, shown / max(0.05, s))

            step(0.0)
            an = _cls("android.animation.ValueAnimator").ofFloat(jarray(jfloat)([_f(0.0), _f(1.0)]))
            an.setDuration(480)
            an.setInterpolator(self._lyr_ease())
            an.addUpdateListener(_anim_proxy()(step))
            st["fly"] = an
            an.start()
            return True

        holder.append(_proxy("android.view.ViewTreeObserver$OnPreDrawListener", "onPreDraw", ret=True)(pre_draw))
        root.getViewTreeObserver().addOnPreDrawListener(holder[0])

    def _lyr_full_ready(self, pm):
        """The lyrics of the playing track are loaded."""
        try:
            return bool(self.lyr_data) and pm is not None and self.lyr_key == self._key(pm)
        except Exception:
            return False

    def _lyr_full_page(self, name):
        st = self._lyr_full
        if not st or name == st["page"]:
            return
        old = None
        with tolerated():
            old = self._lyr_full_art_rect(st)
            self._lyr_full_stop_fly(st)
        st["page"] = name
        st.pop("want_lyrics", None)  # the person chose: stop restoring
        self.p.set_setting("fp_last_page", name)
        with tolerated():  # loading dots only on the lyrics page
            self._lyr_dots_show(bool(self.__dict__.get("_lyr_dots_want")))
        with tolerated():
            self._lyr_full_pill_state()  # the pill's Lyrics chip follows the page
        self._lyr_full_arrange(True)
        if old is not None:
            with tolerated():
                self._lyr_full_fly(st, old)
        ease, sv = self._lyr_ease(), self.lyr_sv
        for v in (st["col"], st["hcol"]):
            with tolerated():
                v.setAlpha(0.0)
                v.animate().alpha(1.0).setStartDelay(140).setDuration(300).start()
        with tolerated():
            sv.animate().cancel()
            if name == "lyrics":
                sv.setAlpha(0.0)
                sv.setTranslationY(_f(self.dp(36)))
                sv.animate().alpha(1.0).translationY(0.0).setStartDelay(100).setDuration(380)\
                    .setInterpolator(ease).start()
            else:
                sv.setVisibility(0)
                sv.animate().alpha(0.0).translationY(_f(self.dp(24))).setStartDelay(0).setDuration(180).start()

                def hide():
                    if self._lyr_full is st and st["page"] != "lyrics":
                        sv.setVisibility(4)
                self.handler.postDelayed(self.Run(hide), 200)
        if name == "lyrics":
            self.handler.postDelayed(self.Run(self._lyr_full_recenter), 120)

    # ---------- small shapes ----------
    def _lyr_full_round(self, color, radius, top_only=False):
        g = _cls("android.graphics.drawable.GradientDrawable")()
        g.setColor(color)
        r = float(radius)
        if top_only:
            g.setCornerRadii(jarray(jfloat)([r, r, r, r, 0.0, 0.0, 0.0, 0.0]))
        else:
            g.setCornerRadius(r)
        return g

    def _lyr_full_pill_state(self):
        """Playback status: the player page's action row shows every toggle."""
        st = self._lyr_full
        if not st:
            return
        acts = st.get("acts")
        if not acts and st.get("loopbtn") is None:
            return
        state = self._pb_state()
        state["page"] = st["page"]
        key = (tuple(sorted(state.items())), id(st.get("pal")))
        if key == st.get("qstate"):
            return
        st["qstate"] = key
        if st.get("loopbtn") is not None:
            with tolerated():
                self._sk_loop_refresh(st, state)
        if acts:
            try:
                self._sk_actions_refresh(st, state)
            except Exception:
                crashlog.crumb("fullscreen actions: " + traceback.format_exc()[-240:])

    def _lyr_full_on_key(self, code, event):
        st = self._lyr_full
        if code == 4 and st and (self.__dict__.get("lyr_sel_mode") or self.lyr_search_on):
            if int(event.getAction()) == 1:
                if self.__dict__.get("lyr_sel_mode"):
                    self._lyr_sel_exit()
                else:
                    self._lyr_search_set(False)
            return True
        if code == 4 and st:
            if int(event.getAction()) == 1:
                self._lyr_full_leave(st)
            return True
        return False

    def _lyr_full_open(self, page=None, drag=0):
        """drag: +1 / -1 when the page is pulled in by a finger from the top / bottom (it then follows the touch)."""
        if self._lyr_full:
            return
        if page is None:
            page = "player"
        self._lyr_full_req = page
        self._lyr_full_drag = int(drag)
        try:
            self._lyr_full_open_impl()
        except Exception as e:
            # never leave the lyrics views stranded outside the player if building the page fails
            st = self._lyr_full
            self._lyr_full_restore()
            with tolerated():
                st["dlg"].dismiss()
            with tolerated():
                self.p._bulletin("Fullscreen: %s" % (str(e)[:140],), error=True)

    def _lyr_full_open_impl(self):
        mc, pm = self._mini_playing()
        if pm is None:
            self.p._bulletin(strings("nothing_is_playing"), error=True)
            return
        act, dp, A = self.act, self.dp, self._lyr_argb
        FL = _cls("android.widget.FrameLayout")
        FLP = _cls("android.widget.FrameLayout$LayoutParams")
        LL = _cls("android.widget.LinearLayout")
        GD = _cls("android.graphics.drawable.GradientDrawable")
        dm = act.getResources().getDisplayMetrics()
        sw, sh = int(dm.widthPixels), int(dm.heightPixels)
        sv = self.lyr_sv
        parent = sv.getParent()
        if parent is None:  # a failed close once left it detached: put it back where it lives
            home = self.__dict__.get("_lyr_home")
            if home:
                home[0].addView(sv, min(int(home[1]), int(home[0].getChildCount())), home[2])
                parent = sv.getParent()
        st = {
            "parent": parent,
            "index": int(parent.indexOfChild(sv)),
            "lp": sv.getLayoutParams(),
            "pad": (int(sv.getPaddingLeft()), int(sv.getPaddingTop()), int(sv.getPaddingRight()), int(sv.getPaddingBottom())),
            "clip": bool(sv.getClipToPadding()),
            "fade": (bool(sv.isVerticalFadingEdgeEnabled()), int(sv.getVerticalFadingEdgeLength())),
            "sv_vis": int(sv.getVisibility()),
            "key": None, "seeking": False, "paused": None, "anims": [], "w": sw, "h": sh, "phase": 0.0,
            "k": self._lyr_full_k(),
            "page": "player",
        }
        if self.__dict__.get("_lyr_full_req") == "lyrics" or self.p.get_setting("fp_last_page", "") == "lyrics":
            if self._lyr_full_ready(pm):
                st["page"] = "lyrics"
            else:  # open on the player now, move to the lyrics once they are there
                st["want_lyrics"] = time.monotonic()
        self._lyr_home = (parent, st["index"], st["lp"])
        dlg = _cls("android.app.Dialog")(act)
        dlg.requestWindowFeature(1)
        root = FL(act)
        base = int(self.c_bg)
        grad = (A(_mix(base, self.c_accent, 0.36)), A(_mix(base, self.c_accent, 0.13)), A(base))
        try:
            ori = _cls("android.graphics.drawable.GradientDrawable$Orientation").TOP_BOTTOM
            root.setBackground(GD(ori, jarray(jint)([jint(c) for c in grad])))
        except Exception:
            root.setBackgroundColor(grad[-1])
        self._lyr_full = st
        st["dlg"] = dlg
        # ambient layers (behind the lyrics)
        with tolerated():
            self._lyr_full_backdrop(st, root)
        st["root"] = root
        st["glit"] = FL(act)
        root.addView(st["glit"], FLP(-1, -1))
        # lyrics, faded out at both edges
        parent.removeView(sv)
        with tolerated():
            sv.setTag("mp_fs")
        with tolerated():
            sv.setVerticalFadingEdgeEnabled(True)
            sv.setFadingEdgeLength(dp(110))
        root.addView(sv, FLP(-1, -1))
        st["ovl"] = []  # the search bar, selection bar and re-sync button live beside the list: bring them along
        for name in ("lyr_btn", "lyr_bar", "lyr_search_bar"):
            with tolerated():
                v = getattr(self, name)
                pv = v.getParent()
                st["ovl"].append((v, pv, int(pv.indexOfChild(v)), v.getLayoutParams()))
        for v, pv, _i, lp in st["ovl"]:
            with tolerated():
                pv.removeView(v)
                root.addView(v, lp)
        with tolerated():
            self.lyr_inset = None
            self._lyr_sync_insets()
        # ----- header: exit | cover | title / artist -----
        sbh = 0
        with tolerated():
            rid = int(act.getResources().getIdentifier("status_bar_height", "dimen", "android"))
            sbh = int(act.getResources().getDimensionPixelSize(rid)) if rid else 0
        st["sbh"] = sbh
        head = LL(act)
        head.setOrientation(0)
        head.setGravity(16)
        head.setPadding(dp(12), sbh + dp(8), dp(12), dp(8))
        st["exit"] = self._lyr_full_glass("collapse", strings("lyrics_exit_fullscreen"), lambda: dlg.dismiss())
        st["menu"] = self._lyr_full_glass("more", strings("lyrics_options"), self._lyr_full_menu)
        st["search"] = self._lyr_full_glass_search(strings("lyrics_search_hint"), self._lyr_toggle_search)
        abox = LL(act)  # search + menu share one glass pill
        abox.setOrientation(0)
        abox.setGravity(17)
        abg = GD()
        abg.setColor(A(0x24FFFFFF))
        abg.setStroke(dp(1), A(0x1FFFFFFF))
        abg.setCornerRadius(float(dp(22)))
        abox.setBackground(abg)
        for k in ("menu", "search"):
            st[k].setBackground(None)
        st["actions"] = abox
        cov = FL(act)
        cbg = GD()
        cbg.setCornerRadius(float(dp(11)))
        cbg.setColor(A(_rgba(_mix(self.c_bg, self.c_text, 0.16), 0xFF)))
        cov.setBackground(cbg)
        with tolerated():
            cov.setClipToOutline(True)
            cov.setElevation(float(dp(6)))
        glyph = self._lyr_full_placeholder()
        cov.addView(glyph, FLP(-1, -1))
        st["cover"] = None
        st["glyph"] = glyph
        try:
            biv = find_class("org.telegram.ui.Components.BackupImageView")(act)
            biv.setRoundRadius(dp(11))
            cov.addView(biv, FLP(-1, -1))
            st["cover"] = biv
        except Exception:
            pass
        st["art_box"] = cov
        st["cbg"] = cbg

        col = LL(act)
        col.setOrientation(1)
        st["title"] = self._text("", 17, self.c_text, bold=True, single=True)
        st["artist"] = self._text("", 13, self.c_sub, single=True)
        col.addView(st["title"], self.LP(-1, -2))
        col.addView(st["artist"], self.LP(-2, -2))
        self._lyr_full_swipe(st["artist"], lambda: self._lyr_full_artist(st))  # tap opens, drags still work
        st["artist"].setOnClickListener(self.Click(lambda v: self._lyr_full_artist(st)))  # screen readers
        st["col"] = col
        trow = LL(act)  # bottom row: [cover on the lyrics page] title / artist ... like
        trow.setOrientation(0)
        trow.setGravity(16)
        trow.setPadding(dp(6), 0, 0, dp(14))
        like = _cls("android.widget.ImageView")(act)
        like.setPadding(dp(10), dp(10), dp(10), dp(10))
        like.setImageResource(self._like_ids[0])
        like.setColorFilter(A(self.c_sub))
        like.setContentDescription(strings("add_to_liked_songs"))
        like.setOnClickListener(self.Click(lambda v: self._lyr_full_like_tap()))
        self._lyr_full_press(like)
        st["trow"], st["like"] = trow, like
        pcol = LL(act)
        pcol.setOrientation(1)
        pcol.setGravity(17)
        root.addView(pcol, FLP(-1, -1))
        st["pcol"] = pcol
        hcol = LL(act)  # the queue header (source of the queue): a tap leaves the page, back to the queue
        hcol.setOrientation(1)
        hcol.setGravity(17)
        st["hover"] = self._text("", 11, self.c_sub, bold=True, gravity=17, single=True)
        st["hsrc"] = self._text("", 16, self.c_text, bold=True, gravity=17, single=True)
        for k in ("hover", "hsrc"):
            st[k].setMaxWidth(dp(300))
            lp = self.LP(-2, -2)
            if k == "hsrc":
                lp.topMargin = dp(4)
            if k == "hover":
                hcol.addView(st[k], lp)
                continue
            row = LL(act)  # [chat / artist / album picture] name [type icon]
            row.setGravity(17)
            st["hav"] = _cls("android.widget.FrameLayout")(act)
            st["hav"].setVisibility(8)
            a = self.LP(dp(20), dp(20))
            a.setMargins(0, 0, dp(7), 0)
            row.addView(st["hav"], a)
            st[k].setMaxWidth(dp(240))
            st[k].setPadding(dp(2), 0, dp(2), 0)  # room for the last glyph of bold text
            row.addView(st[k], self.LP(-2, -2))
            st["htype"] = _cls("android.widget.ImageView")(act)
            st["htype"].setVisibility(8)
            t = self.LP(dp(17), dp(17))
            t.setMargins(dp(5), 0, 0, 0)
            row.addView(st["htype"], t)
            hcol.addView(row, lp)
        hcol.setContentDescription(strings("queue"))
        hcol.setOnClickListener(self.Click(lambda v: self._lyr_full_queue(st)))
        st["hcol"] = hcol
        root.addView(head, FLP(-1, -2, 48))
        # ----- footer: seek bar + prev / play / next -----
        foot = LL(act)
        foot.setOrientation(1)
        foot.setGravity(1)
        foot.setPadding(dp(14), dp(46), dp(14), dp(32))
        seek = LL(act)  # a thick round bar, full width, with the times underneath
        seek.setOrientation(1)
        seek.setPadding(dp(6), 0, dp(6), 0)
        st["cur"] = self._text("0:00", 12, self.c_sub, bold=True, gravity=19, single=True)
        st["rem"] = self._text("-0:00", 12, self.c_sub, bold=True, gravity=21, single=True)
        CSL = _cls("android.content.res.ColorStateList")
        try:
            sb = _cls("android.widget.SeekBar")(act)
            sb.setMax(1000)
            sb.setPadding(0, 0, 0, 0)
            try:
                bgd, fgd = GD(), GD()
                for g_ in (bgd, fgd):
                    g_.setCornerRadius(float(dp(4)))
                bgd.setColor(A(_rgba(self.c_text, 0x30)))
                fgd.setColor(self.c_accent)
                clip = _cls("android.graphics.drawable.ClipDrawable")(fgd, 3, 1)
                ld = _cls("android.graphics.drawable.LayerDrawable")(
                    jarray(_cls("android.graphics.drawable.Drawable"))([bgd, clip]))
                ld.setId(0, 16908288)  # android.R.id.background
                ld.setId(1, 16908301)  # android.R.id.progress
                for i_ in (0, 1):
                    ld.setLayerHeight(i_, dp(8))
                    ld.setLayerGravity(i_, 16)
                sb.setProgressDrawable(ld)
                sb.setThumb(None)  # no thumb
                sb.setSplitTrack(False)
            except Exception:
                crashlog.crumb("fullscreen seek style: " + traceback.format_exc()[-200:])
            sb.setProgressTintList(CSL.valueOf(self.c_accent))
            sb.setProgressBackgroundTintList(CSL.valueOf(A(_rgba(self.c_text, 0x30))))
            sb.setOnSeekBarChangeListener(_seek_proxy()(self._lyr_full_on_seek))
            seek.addView(sb, self.LP(-1, dp(26)))
            st["bar"] = sb
        except Exception:
            st["bar"] = None
            seek.addView(jclass("android.view.View")(act), self.LP(-1, dp(1)))
        times = LL(act)
        times.setOrientation(0)
        times.addView(st["cur"], self.LP(0, -2, 1.0))
        times.addView(st["rem"], self.LP(0, -2, 1.0))
        seek.addView(times, self.LP(-1, -2))
        st["seek"] = seek
        ctl = LL(act)
        ctl.setOrientation(0)
        ctl.setGravity(17)
        ctl.setPadding(0, dp(16), 0, 0)
        tune = None
        st["loopbtn"], st["fchip"] = None, None
        try:
            self._sk_actions_build(st)
        except Exception:
            st["arow"], st["acts"] = None, None
            crashlog.crumb("fullscreen actions build: " + traceback.format_exc()[-240:])

        def flank(key):  # shuffle on the left, repeat on the right of prev / play / next
            ent = (st.get("acts") or {}).get(key)
            if ent is None:
                return _cls("android.view.View")(act)
            return ent["cell"]
        ctl.addView(flank("shuffle"), self.LP(dp(56), dp(56)))
        ctl.addView(self._lyr_full_gap(), self.LP(0, 1, 1.0))
        prev = self._skip_btn(False, lambda: self._lyr_full_skip(-1))
        prev.setPadding(dp(10), dp(10), dp(10), dp(10))
        prev.setContentDescription(strings("previous_track"))
        ctl.addView(prev, self.LP(dp(56), dp(56)))
        ctl.addView(self._lyr_full_gap(), self.LP(0, 1, 1.0))
        play = _cls("android.widget.ImageView")(act)
        pbg = GD()
        pbg.setShape(1)
        pbg.setColor(self.c_player_progress)
        play.setBackground(pbg)
        st["play_bg"] = pbg
        st["pp"] = None
        try:
            pp = find_class("org.telegram.ui.Components.PlayPauseDrawable")(28)
            pp.setColor(-1)
            play.setImageDrawable(pp)
            with tolerated():
                pp.setParent(play)
            st["pp"] = pp
        except Exception:
            play.setImageResource(self._ic_play)
            play.setColorFilter(-1)
        play.setScaleType(_cls("android.widget.ImageView$ScaleType").CENTER)
        play.setContentDescription(strings("play"))
        play.setOnClickListener(self.Click(lambda v: self._lyr_full_toggle()))
        self._lyr_full_press(play)
        ctl.addView(play, self.LP(dp(64), dp(64)))
        ctl.addView(self._lyr_full_gap(), self.LP(0, 1, 1.0))
        st["play"] = play
        nxt = self._skip_btn(True, lambda: self._lyr_full_skip(1))
        nxt.setPadding(dp(10), dp(10), dp(10), dp(10))
        nxt.setContentDescription(strings("next_track"))
        ctl.addView(nxt, self.LP(dp(56), dp(56)))
        ctl.addView(self._lyr_full_gap(), self.LP(0, 1, 1.0))
        song = _ic.view(self, "more", self.c_text, pad=11)
        song.setColorFilter(A(self.c_sub))  # idle tint, like the heart beside it
        song.setContentDescription(strings("track_menu"))
        song.setOnClickListener(self.Click(lambda v: self._lyr_full_song_menu()))
        self._lyr_full_press(song)
        ctl.addView(flank("repeat"), self.LP(dp(56), dp(56)))  # the track menu lives in the page menu
        st["tune"], st["song"] = tune, song
        st["ctl"], st["prev"], st["next"] = ctl, prev, nxt
        st["head"], st["foot"] = head, foot
        side = LL(act)
        side.setOrientation(1)
        side.setGravity(17)
        st["side"] = side
        root.addView(side, FLP(int(max(sw, sh) * 0.42), -1, 3))
        root.addView(foot, FLP(-1, -2, 80))
        self._lyr_full_build_grip(st)
        with tolerated():
            self._lyr_full_swipe(cov, self._lyr_full_toggle_lyrics, cover=True)
            cov.setContentDescription(strings("lyrics"))
        for v in (pcol, head, side, foot, st["glit"], root):  # a swipe down closes the page from anywhere
            with tolerated():
                self._lyr_full_swipe(v)
        for v in (root, head, pcol, side, foot, st["trow"], st["actions"]):  # the flying cover must not be cut off
            with tolerated():
                v.setClipChildren(False)
                v.setClipToPadding(False)
        with tolerated():
            dlg.setOnKeyListener(_key_proxy()(self._lyr_full_on_key))
        dlg.setContentView(root)
        with tolerated():
            root.addOnLayoutChangeListener(_layoutchg_proxy()(lambda: self._lyr_full_turned(st)))
        # bigger type for the dedicated page
        st["sizes"] = self._lyr_full_scale(st["k"])

        def on_dismiss(*a):
            self._lyr_full_restore()
            with tolerated():
                self._lyr_full_msg()
            with tolerated():
                self._lyr_full_unpark()
            with tolerated():
                self._lyr_mini_arm()
            if self.__dict__.pop("_bar_silent", False):  # opened from the chat player bar: back to the chat
                with tolerated():
                    from .. import debuglayer
                    debuglayer.note("fullscreen closed (opened from the bar): closing the hidden editor")
                with tolerated():
                    w = self.dialog.getWindow()
                    w.getDecorView().setAlpha(1.0)  # a kept editor must not come back invisible
                    w.setDimAmount(0.6)
                with tolerated():
                    self.dialog.dismiss()
                self.handler.postDelayed(self.Run(lambda: self._bar_audit(1)), 800)
                self.handler.postDelayed(self.Run(lambda: self._bar_audit(2)), 2200)

        dlg.setOnDismissListener(_dismiss_proxy()(on_dismiss))
        st["win_bg"] = grad[-1]
        with tolerated():
            w = dlg.getWindow()
            w.setLayout(-1, -1)
            w.setBackgroundDrawable(_cls("android.graphics.drawable.ColorDrawable")(grad[-1]))
            w.addFlags(-2147483648)  # the page paints the system bars itself
            self._lyr_full_awake_apply(w)
            w.clearFlags(0x04000000 | 0x08000000)
            # hiding the bars mid-swipe relayouts the screen under the finger: wait until the page has landed
            w.getDecorView().setSystemUiVisibility(_IMMERSIVE)
            w.setStatusBarColor(0)
            w.setNavigationBarColor(grad[-1])
        with tolerated():
            wp = dlg.getWindow().getAttributes()
            wp.layoutInDisplayCutoutMode = 1  # draw into the notch area too
            dlg.getWindow().setAttributes(wp)
        for ms in (250, 900):  # edge-to-edge systems draw under the navigation bar: keep the controls clear of it
            self.handler.postDelayed(self.Run(lambda: self._lyr_full_fit_nav(st)), ms)
        # gentle entrance (a page pulled in by a finger needs none: it is already moving)
        drag = int(self.__dict__.pop("_lyr_full_drag", 0) or 0)
        ease = self._lyr_ease()
        for v, dy in (() if drag else ((head, -dp(14)), (foot, dp(18)))):
            v.setAlpha(0.0)
            v.setTranslationY(float(dy))
            v.animate().alpha(1.0).translationY(0.0).setDuration(460).setInterpolator(ease).start()
        if drag:
            st["drag_open"] = drag
            root.setTranslationY(_f(-drag * sh))  # parked off screen until the first move
        else:
            root.setTranslationY(_f(sh))  # a plain slide up
        with tolerated():
            dlg.getWindow().setWindowAnimations(0)  # the system dialog animation zooms
        st["lin"] = _cls("android.view.animation.LinearInterpolator")()
        st["beat"] = Beat(self)
        self._lyr_full_arrange(True)
        self._lyr_full_apply(self._lyr_full_default_pal())
        with tolerated():  # lyrics still loading when the page opens: the dots belong on this page now
            self._lyr_dots_show(bool(self.__dict__.get("_lyr_dots_want")))
        dlg.show()
        if drag:
            with tolerated():
                self._lyr_full_close_begin(st)  # pivot in the middle, app visible underneath while it slides
        else:
            with tolerated():
                self._lyr_full_close_begin(st)
                root.animate().translationY(_f(0.0)).setStartDelay(0).setDuration(300).setInterpolator(ease)\
                    .withEndAction(self.Run(lambda: self._lyr_full_settled(st))).start()
                self.handler.postDelayed(self.Run(lambda: self._lyr_full_settled(st)), 380)
        with tolerated():
            self._lyr_start()  # keeps the lyrics / progress tick alive even when opened from the queue or library tab
        with tolerated():
            st["orient"] = int(act.getRequestedOrientation())
            self._lyr_full_orient()  # follow the sensor (or stay locked, per the toggle) while the page is open
        _QueueEditorLyricsFull._opened_once = True  # from now on every song is prepared ahead of time
        self._lyr_full_seed(st, self._key(pm))  # cached cover / backdrop / palette: no wait for the first tick
        self._lyr_full_prefetch_later(st, 500)
        def _pill_now():
            with tolerated():
                if self._lyr_full is st:
                    st["qstate"] = None
                    self._lyr_full_pill_state()
        _pill_now()
        for ms in (60, 350):  # and again once laid out, in case the first draw happened before the row had a size
            self.handler.postDelayed(self.Run(_pill_now), ms)
        self._lyr_full_tick(st)
        self._lyr_full_sync(pm, self._key(pm), mc)
        self.handler.postDelayed(self.Run(self._lyr_full_recenter), 120)

    # ---------- text size ----------
    def _lyr_full_k(self):
        try:
            k = float(self.p.get_setting("lyrics_full_scale", 1.3))
        except Exception:
            k = 1.3
        return min(_SCALES, key=lambda s: abs(s - k))

    def _lyr_full_scale(self, k=None):
        """Scale every lyric line's text size; returns the original sizes to restore."""
        if k is None:
            k = (self._lyr_full or {}).get("k", 1.3)
        out = []
        for tv in self.lyr_views:
            with tolerated():
                px = float(tv.getTextSize())
                out.append(px)
                tv.setTextSize(0, px * k)
        _fx.rebuild_later(self)
        return out

    def _lyr_full_set_size(self, k):
        st = self._lyr_full
        if not st:
            return
        st["k"] = k
        self.p.set_setting("lyrics_full_scale", k)
        for tv, px in zip(self.lyr_views, st.get("sizes") or ()):
            with tolerated():
                tv.setTextSize(0, px * k)
        _fx.rebuild_later(self)
        self.handler.postDelayed(self.Run(self._lyr_full_recenter), 200)

    def _lyr_full_recenter(self):
        with tolerated():
            self.lyr_free = False
            a = self.lyr_active
            if 0 <= a < len(self.lyr_views):
                self._lyr_center(self.lyr_views[a])

    def _lyr_full_restore(self):
        st, self._lyr_full = self._lyr_full, None
        if not st:
            return
        self._fs_left = time.monotonic()
        self.p._left_lyrics = st.get("page") == "lyrics"
        with tolerated():
            want = bool(self.__dict__.get("_lyr_dots_want"))
            self._lyr_dots_show(False)
            if want:  # still loading: the dots go back to the lyrics tab
                self._lyr_dots_show(True)
        if st.get("fly") is not None:
            with tolerated():
                st["fly"].cancel()
        with tolerated():
            self.lyr_sv.animate().cancel()
            self.lyr_sv.setAlpha(1.0)
            self.lyr_sv.setTranslationY(0.0)
            self.lyr_sv.setVisibility(st["sv_vis"])
        for an in list(st.get("anims") or ()) + list(st.pop("glit_anims", None) or ()):
            with tolerated():
                an.cancel()
        with tolerated():
            self.handler.removeCallbacks(st.pop("tick_run"))
        with tolerated():
            self.handler.removeCallbacks(st.pop("beat_run"))
        self._glide_stop("_glide_full")
        with tolerated():
            st["beat"].release()
        with tolerated():
            self._motion_drop(st)
        if "orient" in st:
            with tolerated():
                self.act.setRequestedOrientation(st["orient"])
        with tolerated():
            for tv, px in zip(self.lyr_views, st.get("sizes") or ()):
                tv.setTextSize(0, px)
        with tolerated():
            self._lyr_full_repaint()  # self._lyr_full is already None: back to the player's colours
        sv = self.lyr_sv
        with tolerated():
            self._lyr_search_set(False)
            self._lyr_sel_exit(False)
        for v, pv, _i, lp in st.get("ovl") or ():
            with tolerated():
                v.getParent().removeView(v)
        with tolerated():
            sv.getParent().removeView(sv)
        with tolerated():
            l, t, r, b = st["pad"]
            sv.setPadding(l, t, r, b)
            sv.setClipToPadding(st["clip"])
            sv.setVerticalFadingEdgeEnabled(bool(st["fade"][0]))
            sv.setFadingEdgeLength(int(st["fade"][1]))
        with tolerated():
            sv.setTag(None)
            self._glass.force = True  # let glass lay the list out again
        back = [(st["index"], sv, st["parent"], st["lp"])] + [(i, v, pv, lp) for v, pv, i, lp in st.get("ovl") or ()]
        for i, v, pv, lp in sorted(back, key=lambda o: o[0]):
            with tolerated():  # an index past the end would throw: clamp it
                pv.addView(v, min(int(i), int(pv.getChildCount())), lp)
        self._lyr_home = (st["parent"], st["index"], st["lp"])
        with tolerated():
            self.lyr_inset = None
            self._lyr_sync_insets()
        _fx.rebuild_later(self)
        self.handler.postDelayed(self.Run(self._lyr_full_recenter), 120)

    # ---------- player controls ----------
    def _lyr_full_on_seek(self, kind, val):
        st = self._lyr_full
        if not st:
            return
        self._lyr_full_poke()
        if kind == "start":
            st["seeking"] = True
            self._glide_stop("_glide_full")
        elif kind == "change":
            _, pm = self._mini_playing()
            if pm is not None:
                dur = float(pm.getDuration())
                st["cur"].setText(_fmt_time(dur * val / 1000.0))
                st["rem"].setText("-" + _fmt_time(max(0.0, dur - dur * val / 1000.0)))
        elif kind == "stop":
            st["seeking"] = False
            mc, pm = self._mini_playing()
            if pm is not None and st.get("bar") is not None:
                frac = int(st["bar"].getProgress()) / 1000.0
                if self._lyr_full_loading(mc):
                    st["hold_seek"] = (self._key(pm), frac)
                else:
                    with tolerated():
                        mc.seekToProgress(pm, jfloat(frac) if jfloat else frac)
                self.lyr_free = False

    def _lyr_full_index(self, mc, lst):
        """Where the playing song really is in the list (currentPlaylistNum can lag behind queue edits)."""
        with tolerated():
            pm = mc.getPlayingMessageObject()
            if pm is not None:
                n = int(get_private_field(mc, "currentPlaylistNum"))
                if 0 <= n < int(lst.size()):  # usually right: don't walk the whole queue through the bridge
                    m = lst.get(n)
                    if m is not None and m.getId() == pm.getId() and m.getDialogId() == pm.getDialogId():
                        return n
                i = int(self.p._index_of(lst, int(pm.getId()), int(pm.getDialogId())))
                if i >= 0:
                    return i
        return int(get_private_field(mc, "currentPlaylistNum"))

    def _lyr_full_neighbor(self, d, base=None):
        """The message that comes after (d > 0) or before (d < 0) the playing one, in play order."""
        with tolerated():
            mc = self.p._get_mc()
            with tolerated():  # the player builds / syncs this on a skip: do it first, so we read the same order
                self.p._ensure_shuffle_built()
            shuffle_on, rev = self.p._read_order()
            lst = get_private_field(mc, "shuffledPlaylist" if shuffle_on else "playlist")
            if lst is None or int(lst.size()) < 2:
                return None
            cur = self._lyr_full_index(mc, lst) if base is None else int(lst.indexOf(base))
            if cur < 0:
                return None
            playing = self._key(mc.getPlayingMessageObject() if base is None else base)
            size = int(lst.size())
            offline = bool(self.p._offline_active())
            for hop in range(1, size):  # offline mode passes over tracks that aren't on disk
                n = (cur + d * hop) if rev else (cur - d * hop)
                m = lst.get(n % size)
                if m is None or self._key(m) == playing:
                    continue
                if not offline or self.p._is_downloaded(m):
                    return m
        return None

    def _lyr_full_pending(self, st):
        """True while we've asked the player to switch track but it still reports the old one."""
        p = st.get("pend")
        if p is None:
            return False
        cur = None
        with tolerated():
            cur = self._key(self._mini_playing()[1])
        if (cur is not None and cur != p[1]) or time.monotonic() - p[2] > 3.0:
            st["pend"] = None
            return False
        return True

    def _lyr_full_prefetch(self, st, force=False, base=None):
        """Warm the covers of the tracks a swipe brings in (next / previous) so the drag shows them at once."""
        if self._lyr_full is not st or mem_tight():
            return
        want = int(st.get("art_px", 0))
        if want <= 0:
            return
        picks = []
        for d in (1, -1):
            with tolerated():
                m = self._lyr_full_neighbor(d, base)
                if m is not None:
                    picks.append((d, m, self._key(m)))
        sig = tuple(k for _, _, k in picks)
        if not force and st.get("pf_sig") == sig:
            return
        st["pf_sig"] = sig
        for d, m, key in picks:
            with tolerated():
                self.p._emb_fetch(m, lambda: None)  # the small embedded cover first: a quick stand-in
            local = False
            with tolerated():
                local = self._lyr_full_hq_get(m, key, want, lambda b: None)
            if not local:
                with tolerated():  # no local file: warm Telegram's image cache with the filter the page uses
                    pf = st.setdefault("pf", {})
                    if d not in pf:
                        v = find_class("org.telegram.ui.Components.BackupImageView")(self.act)
                        v.setVisibility(4)
                        st["root"].addView(v, _cls("android.widget.FrameLayout$LayoutParams")(self.dp(2), self.dp(2)))
                        pf[d] = v
                    self._load_cover(pf[d], m, 0, self._lyr_full_flt(st), True)

    def _lyr_full_prefetch_later(self, st, ms=700):
        self.handler.postDelayed(self.Run(lambda: self._lyr_full_prefetch(st)), ms)

    def _lyr_full_cover_for(self, m, key):
        """A bitmap for that track from what's already cached, or None."""
        b = _HQS.get(key) or (_SHOWN.get(key) or (None,))[0]
        if b is None:
            with tolerated():
                e = self.p._emb_get(self.p._msg_key(m))
                if e:
                    b = self._as_bitmap(e)
        with tolerated():
            if b is not None and b.isRecycled():
                b = None
        return b

    def _lyr_full_preview(self, st, m):
        """Show the next track's data at once; the player catches up a moment later."""
        key = self._key(m)
        st["key"] = key
        with tolerated():
            self._motion_still_clear(st, keep=key)
        st["title"].setText(self._title_of(m))
        st["artist"].setText(self._author_of(m))
        with tolerated():
            self._glide_stop("_glide_full"); st["bar"].setProgress(0)
            st["cur"].setText(_fmt_time(0.0))
        biv = st.get("cover")
        if biv is not None:
            b = self._lyr_full_cover_for(m, key)
            if b is not None:
                biv.setImageBitmap(b)
                self._lyr_full_art_fade(st, key)
                st["art_copy"], st["art_key"], st["art_rank"] = b, key, 3
                st["own"] = None
                st["glyph"].setVisibility(8)
            else:
                st["art_copy"], st["art_key"], st["bmp"], st["art_rank"] = None, None, None, 0
                st["own"] = None
                with tolerated():  # not cached yet: empty rather than the previous song's picture
                    biv.getImageReceiver().clearImage()
                    st["glyph"].setVisibility(0)
                with tolerated():
                    if self._load_cover(biv, m, 0, self._lyr_full_flt(st), True):
                        st["own"] = key
        res = _LOOKS.get(key)
        if res is not None:
            _LOOKS.move_to_end(key)
            self._lyr_full_show_look(st, key, res)

    def _lyr_full_flt(self, st):
        d = max(96, int(st.get("art_px", 0) / max(0.5, float(self.density))))
        return "%d_%d" % (d, d)

    def _lyr_full_skip(self, d, preview=True, swipe=False):
        with tolerated():
            mc, pm = self._mini_playing()
            if pm is None:
                return
            st = self._lyr_full
            m = self._lyr_full_neighbor(d) if st else None
            old = self._key(pm)
            if d < 0 and not swipe and int(pm.audioProgressSec) > 10:
                m = None  # "previous" only restarts this song: nothing new to show
            with tolerated():  # make the player count from the same place the preview did
                shuffle_on, _ = self.p._read_order()
                lst = get_private_field(mc, "shuffledPlaylist" if shuffle_on else "playlist")
                i = self._lyr_full_index(mc, lst)
                if 0 <= i < int(lst.size()):
                    self.p._set_int_field(mc, "currentPlaylistNum", i)
                    if d < 0 and swipe:
                        lst.get(i).audioProgressSec = 0
            if st and m is not None:  # set before the call: it notifies listeners while still on the old song
                st["pend"] = (self._key(m), old, time.monotonic())
            if st and swipe:
                st["quiet"] = time.monotonic() + 4.0
            if d > 0:
                mc.playNextMessage()
            else:
                if swipe:
                    setattr(pm, "audioProgressSec", 0)
                mc.playPreviousMessage()
            if st and m is not None and preview:
                self._lyr_full_preview(st, m)
            for ms in (40, 160, 420):  # don't wait for the next lyrics tick to notice the change
                self.handler.postDelayed(self.Run(lambda: self._lyr_update() if self._lyr_full else None), ms)

    def _lyr_full_toggle(self):
        with tolerated():
            mc, pm = self._mini_playing()
            if pm is None:
                return
            st = self._lyr_full
            if st and self._lyr_full_loading(mc):  # the player ignores pause now: apply it once loaded
                key = self._key(pm)
                st["hold"] = None if st.get("hold") == key else key
            elif bool(mc.isMessagePaused()):
                mc.playMessage(pm)
            else:
                mc.pauseMessage(pm)
            self._lyr_update()

    @staticmethod
    def _lyr_full_loading(mc):
        try:
            return bool(mc.isDownloadingCurrentMessage())
        except Exception:
            return False

    # ---------- per-tick sync (called from _lyr_update) ----------
    def _lyr_full_sync(self, pm, key, mc):
        st = self._lyr_full
        if not st:
            return
        with tolerated():
            # not copied from the editor header: that one reads "Library" / "Stats" on those tabs
            count, overline = self._queue_overline()
            name = self._queue_detail_name() if count else strings("queue")
            for k, t in (("hover", overline), ("hsrc", str(name))):
                if st.get("_h_" + k) != t:
                    st["_h_" + k] = t
                    st[k].setText(t)
        with tolerated():
            sig = str(self._hdr_source())
            if sig != st.get("hsig"):
                st["hsig"] = sig
                self._lyr_full_header_icon(st)
        with tolerated():
            if st["key"] != key and not (st.get("swipe_busy") or self._lyr_full_pending(st)):
                st["key"] = key
                if time.monotonic() > st.get("quiet", 0.0):  # not a swiped song change
                    self._lyr_full_poke()
                if st.get("swipe_in") is not None:
                    self.handler.postDelayed(self.Run(lambda: self._lyr_full_swipe_in(st)), 220)
                # a different track than the page shows (auto-advance, queue pick, or a skip preview that guessed
                # wrong): drop the old cover / progress now instead of showing them under the new title
                self._lyr_full_preview(st, pm)
                self._lyr_full_prefetch_later(st)
            with tolerated():
                self._lyr_full_like_refresh(st, pm)
            loading = self._lyr_full_loading(mc)
            seek = st.get("hold_seek")
            if seek is not None and (seek[0] != key or not loading):
                st["hold_seek"] = None
                if seek[0] == key:
                    with tolerated():
                        mc.seekToProgress(pm, jfloat(seek[1]) if jfloat else seek[1])
                seek = None
            held = st.get("hold")
            if held is not None and (held != key or not loading):
                st["hold"] = None
                if held == key:
                    with tolerated():
                        mc.pauseMessage(pm)
            if not st["seeking"]:
                dur = float(pm.getDuration())
                pr = seek[1] if seek is not None else max(0.0, min(1.0, float(pm.audioProgress)))
                if st.get("bar") is not None:
                    self._glide(st["bar"], pr, "_glide_full")
                st["cur"].setText(_fmt_time(dur * pr))
                st["rem"].setText("-" + _fmt_time(max(0.0, dur - dur * pr)))
            self._lyr_full_ph_sync(st)
            paused = st.get("hold") == key or bool(mc.isMessagePaused())
            if paused != st["paused"]:
                st["paused"] = paused
                if st["pp"] is not None:
                    st["pp"].setPause(not paused, True)
                else:
                    st["play"].setImageResource(self._ic_play if paused else self._ic_pause)
