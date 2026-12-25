import colorsys
import os
import threading
import time
from ..compat import find_class, jarray, jclass, jfloat, jint, run_on_ui_thread
from elyx import strings
from ..android import _cls, _mediastore_save, _mix
from ..safe import tolerated
from .. import fsio
from . import vazir as _vz

MAX_SEL = 8
CARD_W = 1080
CARD_MIN_H = 1080
CARD_MAX_H = 1440
_PAD = 84
_BRAND = "Music +"
_HANDLE = "@AJ_Plugins"


def _i(c):
    pass
    return ((int(c) & 0xFFFFFFFF) ^ 0x80000000) - 0x80000000


def _J(c):
    pass
    c = _i(c)
    return jint(c) if jint is not None else c


def _rgb(r, g, b, a=255):
    return _i((int(a) << 24) | (int(r) << 16) | (int(g) << 8) | int(b))


def _with_alpha(c, a):
    return _i((int(a) << 24) | (int(c) & 0xFFFFFF))


def _luma(c):
    c = int(c)
    return (0.299 * ((c >> 16) & 255) + 0.587 * ((c >> 8) & 255) + 0.114 * (c & 255)) / 255.0


class _QueueEditorLyricsShare:


    def _lyr_sel_state(self):
        d = self.__dict__
        if "lyr_sel" not in d:
            self.lyr_sel = set()
            self.lyr_sel_mode = False
        return self.lyr_sel

    def _lyr_selectable(self, i):
        data = self.lyr_data
        if not data or not 0 <= i < len(data["lines"]):
            return False
        return bool((data["lines"][i]["text"] or "").strip())



    def _lyr_row_click(self, i):
        if self.__dict__.get("lyr_sel_mode"):
            self._lyr_toggle(i)
        elif self._lyr_synced():
            if self.__dict__.get("_lyr_full") and i == self.lyr_active:
                self.lyr_free = False
                self._lyr_full_poke()  # tapping the playing line shows the controls without restarting it
                return
            self._lyr_seek(i)

    def _lyr_row_long(self, i):
        if not self._lyr_selectable(i):
            return True
        if not self.__dict__.get("lyr_sel_mode"):
            self._lyr_sel_enter()
        if i not in self._lyr_sel_state():
            self._lyr_toggle(i)
        with tolerated():
            self.lyr_sv.performHapticFeedback(0)
        return True

    def _lyr_toggle(self, i):
        sel = self._lyr_sel_state()
        if i in sel:
            sel.discard(i)
        else:
            if not self._lyr_selectable(i):
                return
            sel.add(i)
        self._lyr_sel_style(i)
        self._lyr_bar_refresh()

    def _lyr_sel_style(self, i):
        views = self.lyr_views
        if not 0 <= i < len(views):
            return
        on = i in self._lyr_sel_state()
        self._lyr_sel_bg(i)
        self._lyr_sel_bg(i - 1)
        self._lyr_sel_bg(i + 1)
        if on:
            self._lyr_color(i, self.c_text)
        elif i != self.lyr_active:
            self._lyr_color(i, self._lyr_dim())
        self._lyr_level(i, self.lyr_active)

    def _lyr_sel_bg(self, i):
        pass
        views = self.lyr_views
        if not 0 <= i < len(views):
            return
        sel = self._lyr_sel_state()
        tv = views[i]
        with tolerated():
            if i not in sel:
                self._lyr_search_paint(i)  # no selection wash: keep (or clear) the search highlight
                return
            r = float(self.dp(14))
            t = r if (i - 1) not in sel else 0.0
            b = r if (i + 1) not in sel else 0.0
            bg = jclass("android.graphics.drawable.GradientDrawable")()
            fl = (lambda v: jfloat(v)) if jfloat is not None else float
            bg.setCornerRadii(jarray(jfloat)([fl(t), fl(t), fl(t), fl(t), fl(b), fl(b), fl(b), fl(b)]))
            bg.setColor(_with_alpha(self.c_accent, 0x30))
            tv.setBackground(bg)

    def _lyr_select_all(self):
        """Select every non-empty line; if they are all selected already, clear the selection."""
        data = self.lyr_data
        if not data:
            return
        sel = self._lyr_sel_state()
        every = {i for i in range(len(data["lines"])) if self._lyr_selectable(i)}
        if not every:
            return
        target = set() if every <= sel else every
        for i in sorted(sel ^ target):
            if i in target:
                sel.add(i)
            else:
                sel.discard(i)
            self._lyr_sel_style(i)
        self._lyr_bar_refresh()

    def _lyr_sel_clear_views(self):
        for i in list(self._lyr_sel_state()):
            self._lyr_sel_state().discard(i)
            self._lyr_sel_style(i)



    def _lyr_sel_enter(self):
        self._lyr_sel_state()
        if self.lyr_sel_mode or not self.lyr_data:
            return
        self.lyr_sel_mode = True
        self.lyr_free = True
        self._lyr_cancel_anim()
        self._lyr_btn_show(False)
        with tolerated():
            self.lyr_col.setPadding(self.lyr_col.getPaddingLeft(), self.lyr_col.getPaddingTop(),
                                    self.lyr_col.getPaddingRight(), self.dp(24 + 84))
        self._lyr_bar_refresh()
        bar = self.lyr_bar
        with tolerated():
            bar.animate().cancel()
            bar.setTranslationY(float(self.dp(24)))
            bar.setAlpha(0.0)
            bar.setVisibility(0)
            bar.animate().alpha(1.0).translationY(0.0).setDuration(240).setInterpolator(self._lyr_ease()).start()

    def _lyr_sel_exit(self, resync=True):
        self._lyr_sel_state()
        if not self.lyr_sel_mode:
            return
        self.lyr_sel_mode = False
        self._lyr_sel_clear_views()
        bar = self.lyr_bar
        with tolerated():
            bar.animate().cancel()
            def gone():
                if not self.lyr_sel_mode:
                    bar.setVisibility(8)
            bar.animate().alpha(0.0).translationY(float(self.dp(24))).setDuration(180).withEndAction(self.Run(gone)).start()
        with tolerated():
            self.lyr_col.setPadding(self.lyr_col.getPaddingLeft(), self.lyr_col.getPaddingTop(),
                                    self.lyr_col.getPaddingRight(), self.dp(24))
        if resync:
            self.lyr_free = False
            self.lyr_last_user = 0.0

    def _lyr_sel_reset(self):
        pass
        d = self.__dict__
        if "lyr_sel" not in d:
            return
        self.lyr_sel.clear()
        if self.lyr_sel_mode:
            self.lyr_sel_mode = False
            with tolerated():
                self.lyr_bar.animate().cancel()
                self.lyr_bar.setVisibility(8)
            with tolerated():
                self.lyr_col.setPadding(self.lyr_col.getPaddingLeft(), self.lyr_col.getPaddingTop(),
                                        self.lyr_col.getPaddingRight(), self.dp(24))



    def _lyr_build_bar(self, page, FLP):
        LL = jclass("android.widget.LinearLayout")
        dp = self.dp
        bar = LL(self.act)
        bar.setOrientation(0)
        bar.setGravity(16)
        bar.setPadding(dp(6), dp(6), dp(8), dp(6))
        bg = jclass("android.graphics.drawable.GradientDrawable")()
        bg.setCornerRadius(float(dp(30)))
        bg.setColor(_i(_mix(self.c_bg, self.c_text, 0.12)))
        bg.setStroke(dp(1), _with_alpha(self.c_text, 0x26))
        bar.setBackground(bg)
        with tolerated():
            bar.setElevation(float(dp(10)))
        close = self._glyph_icon(("msg_close", "actionbar_close"), self.c_text, pad=9)
        close.setContentDescription(strings("cancel"))
        close.setOnClickListener(self.Click(lambda v: self._lyr_sel_exit()))
        with tolerated():
            self._press_fx(close)
        bar.addView(close, self.LP(dp(40), dp(40)))
        sa = self._glyph_icon(("msg_select", "msg_check_s", "checkbig"), self.c_text, pad=9)
        sa.setContentDescription(strings("select_all"))
        sa.setOnClickListener(self.Click(lambda v: self._lyr_select_all()))
        with tolerated():
            self._press_fx(sa)
        bar.addView(sa, self.LP(dp(40), dp(40)))
        self.lyr_bar_count = self._text("", 14, self.c_text, bold=True, single=True)
        self.lyr_bar_count.setMinWidth(dp(78))
        self.lyr_bar_count.setPadding(dp(2), 0, dp(10), 0)
        bar.addView(self.lyr_bar_count, self.LP(-2, -2))
        self.lyr_bar_copy = self._lyr_bar_btn(("msg_copy", "msg_copy_filled"), strings("lyrics_copy"), False,
                                              self._lyr_copy)
        bar.addView(self.lyr_bar_copy, self.LP(-2, dp(40)))
        gap = jclass("android.view.View")(self.act)
        bar.addView(gap, self.LP(dp(6), dp(1)))
        self.lyr_bar_share = self._lyr_bar_btn(("msg_share", "msg_shareout"), strings("lyrics_share"), True,
                                               self._lyr_share)
        bar.addView(self.lyr_bar_share, self.LP(-2, dp(40)))
        bar.setVisibility(8)
        bar.setAlpha(0.0)
        page.addView(bar, FLP(-2, -2, 81))
        self.lyr_bar = bar
        self.lyr_bar_bg = bg
        self._lyr_bar_refresh()

    def _lyr_bar_btn(self, icons, label, filled, fn):
        LL = jclass("android.widget.LinearLayout")
        dp = self.dp
        b = LL(self.act)
        b.setOrientation(0)
        b.setGravity(17)
        b.setPadding(dp(12), 0, dp(16), 0)
        fg = self.c_accent
        if filled:
            bg = jclass("android.graphics.drawable.GradientDrawable")()
            bg.setCornerRadius(float(dp(20)))
            bg.setColor(_i(self.c_accent))
            b.setBackground(bg)
            fg = _rgb(255, 255, 255) if _luma(self.c_accent) < 0.62 else _rgb(20, 20, 20)
        b.addView(self._glyph_icon(icons, fg, pad=0), self.LP(dp(18), dp(18)))
        t = self._text(label, 14, fg, bold=True, single=True)
        t.setPadding(dp(7), 0, 0, 0)
        b.addView(t, self.LP(-2, -2))
        b.setOnClickListener(self.Click(lambda v: fn()))
        b.setContentDescription(label)
        with tolerated():
            self._press_fx(b)
        return b

    def _lyr_bar_refresh(self):
        n = len(self._lyr_sel_state())
        with tolerated():
            self.lyr_bar_count.setText(strings("lyrics_n_selected", n) if n else strings("lyrics_select_lines"))
            on = n > 0
            for b in (self.lyr_bar_copy, self.lyr_bar_share):
                b.setEnabled(on)
                b.setAlpha(1.0 if on else 0.38)
        with tolerated():
            self.lyr_bar_bg.setColor(_i(_mix(self.c_bg, self.c_text, 0.12)))



    def _lyr_selected(self):
        sel = sorted(self._lyr_sel_state())
        data = self.lyr_data
        return [(i, (data["lines"][i]["text"] or "").strip()) for i in sel
                if data and 0 <= i < len(data["lines"])]

    def _lyr_copy(self):
        items = self._lyr_selected()
        if not items:
            return
        ok = False
        with tolerated():
            cm = self.act.getSystemService("clipboard")
            cm.setPrimaryClip(jclass("android.content.ClipData").newPlainText(
                "Lyrics", "\n".join(t for _, t in items)))
            ok = True
        self.p._bulletin(strings("lyrics_copied") if ok else strings("lyrics_copy_failed"), error=not ok)
        if ok:
            self._lyr_sel_exit()



    def _lyr_cover_bitmap(self):
        bmp = None
        with tolerated():
            art = getattr(self, "cover", None)
            if art is not None:
                receiver = art.getImageReceiver()
                for name in ("getBitmapSafe", "getBitmap", "getBitmapDrawable"):
                    with tolerated():
                        bmp = self._as_bitmap(getattr(receiver, name)())
                        if bmp is not None:
                            break
                if bmp is None:
                    bmp = self._as_bitmap(art.getDrawable())
        if bmp is None:
            return None
        with tolerated():
            if bool(bmp.isRecycled()):
                return None
        try:

            return bmp.copy(_cls("android.graphics.Bitmap$Config").ARGB_8888, False)
        except Exception:
            return None

    def _lyr_share(self):
        items = self._lyr_selected()
        if not items:
            return
        if len(items) > MAX_SEL:  # the card only fits so many lines; copy has no limit
            self.p._bulletin(strings("lyrics_share_limit", MAX_SEL), error=True)
            return
        title = artist = ""
        with tolerated():
            mc, pm = self._mini_playing()
            if pm is not None:
                title, artist = self._title_of(pm), self._author_of(pm)
        cover = self._lyr_cover_bitmap()
        groups, last = [], None
        for i, t in items:
            if last is not None and i == last + 1:
                groups[-1].append(t)
            else:
                groups.append([t])
            last = i
        self.p._bulletin(strings("lyrics_making_card"))
        def work():
            try:
                path = self._lyr_render_card(groups, str(title or ""), str(artist or ""), cover)
                err = None
            except Exception as e:
                path, err = None, "%s: %s" % (type(e).__name__, str(e)[:80])
            run_on_ui_thread(lambda: self._lyr_card_ready(path, err, title, artist, groups))
        threading.Thread(target=work, daemon=True, name="MusicPlus-lyr-card").start()

    def _lyr_card_ready(self, path, err, title, artist, groups):
        if not path:
            self.p._bulletin(strings("lyrics_card_failed") + (" (%s)" % err if err else ""), error=True)
            return
        caption = " — ".join(x for x in (str(title), str(artist)) if x)
        if self._lyr_send_card(path, caption):
            self._lyr_sel_exit()

    def _lyr_send_card(self, path, caption):
        ctx = self.act
        Intent = jclass("android.content.Intent")
        uri = None
        with tolerated():
            FP = find_class("androidx.core.content.FileProvider")
            uri = FP.getUriForFile(ctx, str(ctx.getPackageName()) + ".provider",
                                   jclass("java.io.File")(path))
        if uri is None:
            def write(stream):
                fis = jclass("java.io.FileInputStream")(path)
                try:
                    buf = jclass("java.lang.reflect.Array").newInstance(jclass("java.lang.Byte").TYPE, 16384)
                    while True:
                        n = int(fis.read(buf))
                        if n < 0:
                            break
                        stream.write(buf, 0, n)
                finally:
                    fis.close()
            with tolerated():
                uri = _mediastore_save(ctx, "images", os.path.basename(path), "image/png", write)
        if uri is None:
            with tolerated():
                ok, _ = self.p._xfer_send_saved(path, caption or None)
                if ok:
                    self.p._bulletin(strings("sent_to_saved_messages"))
                    return True
            self.p._bulletin(strings("lyrics_card_failed"), error=True)
            return False
        try:
            it = Intent(Intent.ACTION_SEND)
            it.setType("image/png")
            it.putExtra(Intent.EXTRA_STREAM, uri)
            if caption:
                it.putExtra(Intent.EXTRA_TEXT, str(caption))
            it.addFlags(int(Intent.FLAG_GRANT_READ_URI_PERMISSION))
            ch = Intent.createChooser(it, strings("lyrics_share"))
            ctx.startActivity(ch)
            return True
        except Exception as e:
            self.p._bulletin(strings("lyrics_card_failed") + " (%s)" % type(e).__name__, error=True)
            return False



    @staticmethod
    def _lyr_card_colors(cover):
        pass
        h, s = 0.62, 0.55
        if cover is not None:
            with tolerated():
                small = _cls("android.graphics.Bitmap").createScaledBitmap(cover, 8, 8, True)
                best, best_score, tr, tg, tb = None, -1.0, 0, 0, 0
                for y in range(8):
                    for x in range(8):
                        px = int(small.getPixel(x, y)) & 0xFFFFFFFF
                        r, g, b = (px >> 16) & 255, (px >> 8) & 255, px & 255
                        tr, tg, tb = tr + r, tg + g, tb + b
                        hh, ss, vv = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
                        score = ss * (0.35 + vv)
                        if score > best_score:
                            best_score, best = score, (hh, ss)
                if best is not None and best[1] > 0.10:
                    h, s = best
                else:
                    hh, ss, vv = colorsys.rgb_to_hsv(tr / 64 / 255.0, tg / 64 / 255.0, tb / 64 / 255.0)
                    h, s = hh, min(ss, 0.2)
        s = max(0.25, min(0.85, s)) if s > 0.2 else s
        top = [int(c * 255) for c in colorsys.hsv_to_rgb(h, s, 0.46)]
        bot = [int(c * 255) for c in colorsys.hsv_to_rgb(h, min(1.0, s + 0.05), 0.16)]
        glow = [int(c * 255) for c in colorsys.hsv_to_rgb(h, max(0.0, s - 0.15), 0.95)]
        return _rgb(*top), _rgb(*bot), _rgb(*glow)

    def _lyr_brand_bitmap(self):
        with tolerated():
            from .. import brand
            raw = brand.icon_bytes()
            return _cls("android.graphics.BitmapFactory").decodeByteArray(raw, 0, len(raw))
        return None

    def _lyr_render_card(self, groups, title, artist, cover):
        Bitmap = _cls("android.graphics.Bitmap")
        Config = _cls("android.graphics.Bitmap$Config")
        Canvas = _cls("android.graphics.Canvas")
        Paint = _cls("android.graphics.Paint")
        Typeface = _cls("android.graphics.Typeface")
        Shader = _cls("android.graphics.Shader$TileMode")
        LG = _cls("android.graphics.LinearGradient")
        RG = _cls("android.graphics.RadialGradient")
        RectF = _cls("android.graphics.RectF")
        Path = _cls("android.graphics.Path")
        Dir = _cls("android.graphics.Path$Direction")
        SLB = _cls("android.text.StaticLayout$Builder")
        Align = _cls("android.text.Layout$Alignment")
        Trunc = _cls("android.text.TextUtils$TruncateAt")
        W, pad = CARD_W, _PAD
        tw = W - 2 * pad
        WHITE = _rgb(255, 255, 255)

        def face(name, style=0):
            with tolerated():
                return Typeface.create(name, style)
            return Typeface.DEFAULT_BOLD if style else Typeface.DEFAULT

        TextPaint = _cls("android.text.TextPaint")

        roles = {}

        def paint(size, color, tf, spacing=None, role="regular"):
            p = TextPaint(1)
            roles[id(p)] = (role, spacing, tf)
            p.setTextSize(float(size))
            p.setColor(_J(color))
            p.setTypeface(tf)
            if spacing is not None:
                with tolerated():
                    p.setLetterSpacing(float(spacing))
            return p

        def layout(text, p, width, max_lines=0, ellipsize=False, mult=1.0):
            role, spacing, tf0 = roles.get(id(p), ("regular", None, None))
            persian = _vz.has_arabic_script(text)
            vtf = _vz.typeface(self.act, role) if persian else None
            with tolerated():
                if vtf is not None:
                    p.setTypeface(vtf)
                    p.setLetterSpacing(0.0)
                elif tf0 is not None:
                    p.setTypeface(tf0)
                    if spacing is not None:
                        p.setLetterSpacing(float(spacing))
            b = SLB.obtain(text, 0, len(text), p, int(width))
            b.setAlignment(Align.ALIGN_NORMAL)
            with tolerated():
                b.setTextDirection(_cls("android.text.TextDirectionHeuristics").FIRSTSTRONG_LTR)
            with tolerated():
                b.setLineSpacing(0.0, float(mult))
            if max_lines:
                b.setMaxLines(int(max_lines))
            if ellipsize:
                b.setEllipsize(Trunc.END)
            return b.build()

        head_h = 132
        foot_h = 44
        top_block = pad + head_h + 70
        bottom_block = pad + foot_h + 64
        text_cap = CARD_MAX_H - top_block - bottom_block
        gap_between = 56
        lyric_tf = face("sans-serif-black", 0)
        if lyric_tf is None:
            lyric_tf = Typeface.DEFAULT_BOLD
        flat = [list(g) for g in groups]
        truncated = False
        while True:
            chosen = None
            for size in range(80, 43, -4):
                lp = paint(size, WHITE, lyric_tf, -0.01, "bold")
                lays = [layout("\n".join(g), lp, tw, mult=1.1) for g in flat]
                total = sum(int(l.getHeight()) for l in lays) + gap_between * (len(lays) - 1)
                if total <= text_cap:
                    chosen = (lp, lays, total)
                    break
                chosen = (lp, lays, total)
            if chosen[2] <= text_cap or sum(len(g) for g in flat) <= 1:
                break

            flat[-1].pop()
            if not flat[-1]:
                flat.pop()
            truncated = True
        lp, lays, total = chosen
        if truncated and flat:
            flat[-1][-1] = flat[-1][-1].rstrip(" ,.;:!?") + "…"
            lays = [layout("\n".join(g), lp, tw, mult=1.1) for g in flat]
            total = sum(int(l.getHeight()) for l in lays) + gap_between * (len(lays) - 1)
        H = max(CARD_MIN_H, min(CARD_MAX_H, top_block + total + bottom_block))

        c_top, c_bot, c_glow = self._lyr_card_colors(cover)
        bmp = Bitmap.createBitmap(int(W), int(H), Config.ARGB_8888)
        cv = Canvas(bmp)
        bgp = Paint(1)
        bgp.setShader(LG(0.0, 0.0, 0.0, float(H), _J(c_top), _J(c_bot), Shader.CLAMP))
        cv.drawRect(0.0, 0.0, float(W), float(H), bgp)
        glow = Paint(1)
        glow.setShader(RG(float(W) * 0.92, 0.0, float(W) * 0.85, _J(_with_alpha(c_glow, 0x4A)),
                          _J(_with_alpha(c_glow, 0)), Shader.CLAMP))
        cv.drawRect(0.0, 0.0, float(W), float(H), glow)
        with tolerated():
            n = 128
            raw = os.urandom(n * n)
            px = jarray(jint)([_J(0x08000000 | (b << 16) | (b << 8) | b) for b in raw])
            tile = Bitmap.createBitmap(px, n, n, Config.ARGB_8888)
            T = _cls("android.graphics.Shader$TileMode")
            noise = Paint(0)
            noise.setShader(_cls("android.graphics.BitmapShader")(tile, T.REPEAT, T.REPEAT))
            cv.drawRect(0.0, 0.0, float(W), float(H), noise)


        cx0, cy0 = float(pad), float(pad)
        box = RectF(cx0, cy0, cx0 + head_h, cy0 + head_h)
        if cover is not None:
            cv.save()
            pth = Path()
            pth.addRoundRect(box, 22.0, 22.0, Dir.CW)
            cv.clipPath(pth)
            bw, bh = int(cover.getWidth()), int(cover.getHeight())
            side = min(bw, bh)
            left, top = (bw - side) // 2, (bh - side) // 2
            src = _cls("android.graphics.Rect")(int(left), int(top), int(left + side), int(top + side))
            cv.drawBitmap(cover, src, box, Paint(3))
            cv.restore()
        else:
            ph = Paint(1)
            ph.setColor(_J(_rgb(255, 255, 255, 36)))
            cv.drawRoundRect(box, 22.0, 22.0, ph)
        tx = pad + head_h + 36
        tcw = W - pad - tx
        tl = layout(title or "—", paint(40, WHITE, face("sans-serif-medium", 0), role="medium"), tcw, 1, True)
        al = layout(artist, paint(34, _rgb(255, 255, 255, 170), face("sans-serif", 0), role="regular"), tcw, 1, True) if artist else None
        block = int(tl.getHeight()) + (8 + int(al.getHeight()) if al is not None else 0)
        ty = cy0 + (head_h - block) / 2.0
        cv.save()
        cv.translate(float(tx), float(ty))
        tl.draw(cv)
        if al is not None:
            cv.translate(0.0, float(int(tl.getHeight()) + 8))
            al.draw(cv)
        cv.restore()


        free_top, free_bot = pad + head_h + 40, H - bottom_block + 20
        y = free_top + max(0, (free_bot - free_top - total) / 2.0)
        for l in lays:
            cv.save()
            cv.translate(float(pad), float(y))
            l.draw(cv)
            cv.restore()
            y += int(l.getHeight()) + gap_between


        fy = H - pad
        mark = self._lyr_brand_bitmap()
        ih = 44.0
        iw = ih * 0.813
        if mark is not None:
            iy = fy - 14 - ih / 2.0
            dst = RectF(float(pad), float(iy), float(pad) + iw, float(iy) + ih)
            srcr = _cls("android.graphics.Rect")(0, 0, int(mark.getWidth()), int(mark.getHeight()))
            cv.drawBitmap(mark, srcr, dst, Paint(3))
            nx = pad + iw + 20
        else:
            nx = pad
        name_p = paint(34, WHITE, face("sans-serif-medium", 0), 0.04, "medium")
        cv.drawText(_BRAND, float(nx), float(fy - 2), name_p)
        hp = paint(28, _rgb(255, 255, 255, 120), face("sans-serif", 0), 0.02)
        hw = float(hp.measureText(_HANDLE))
        cv.drawText(_HANDLE, float(W - pad) - hw, float(fy - 3), hp)

        ctx = self.act
        d = fsio.cache_subdir(ctx, "musicplus_lyric_cards", fresh=True)
        path = os.path.join(d, "MusicPlus-lyrics-%s.png" % time.strftime("%Y%m%d-%H%M%S"))
        out = jclass("java.io.FileOutputStream")(path)
        try:
            ok = bool(bmp.compress(_cls("android.graphics.Bitmap$CompressFormat").PNG, 100, out))
            out.flush()
        finally:
            out.close()
        with tolerated():
            bmp.recycle()
        if not ok:
            raise RuntimeError("png encode failed")
        return path
