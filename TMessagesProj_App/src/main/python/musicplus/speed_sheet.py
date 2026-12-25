from .compat import jarray, jclass, jfloat
from elyx import strings
from .android import _mix, _seek_proxy, _wide_px
from .glass import _attach_sheet_drag
from .safe import tolerated
from . import icons as _ic
from .sheets import _PlaybackSheet


class _SpeedSheet(_PlaybackSheet):
    """The same bottom sheet as the others, holding just the current speed and pitch rows."""

    def show(self):
        act, dp, LP, p = self.act, self.dp, self.LP, self.p
        LL = jclass("android.widget.LinearLayout")
        SV = jclass("android.widget.ScrollView")
        Dialog = jclass("android.app.Dialog")
        GD = jclass("android.graphics.drawable.GradientDrawable")
        CD = jclass("android.graphics.drawable.ColorDrawable")
        View = jclass("android.view.View")
        SeekBar = jclass("android.widget.SeekBar")
        SRC_IN = jclass("android.graphics.PorterDuff$Mode").SRC_IN
        dlg = Dialog(act)
        dlg.requestWindowFeature(1)
        root = LL(act)
        root.setOrientation(1)
        bg = GD()
        bg.setColor(self.c_bg)
        r = float(dp(16))
        bg.setCornerRadii(jarray(jfloat)([r, r, r, r, 0.0, 0.0, 0.0, 0.0]))
        root.setBackground(bg)
        root.setPadding(0, 0, 0, dp(12))
        grab = LL(act)
        grab.setGravity(17)
        gp = View(act)
        gg = GD()
        gg.setColor(_mix(self.c_bg, self.c_sub, 0.5))
        gg.setCornerRadius(float(dp(2)))
        gp.setBackground(gg)
        grab.addView(gp, LP(dp(36), dp(4)))
        root.addView(grab, LP(-1, dp(18)))
        refreshers = []
        ed = self._ed()

        def sync():
            for fn in refreshers:
                with tolerated():
                    fn()
            self._refresh()
            with tolerated():
                if ed is not None:
                    ed._pp_refresh_player()

        def apply_pb():
            (ed if ed is not None else self)._pb_apply(True)

        def get_speed():
            try:
                return round(float(p._pb_settings()[0]), 2)
            except Exception:
                return 1.0

        def get_pitch():
            try:
                return int(p._pb_settings()[1])
            except Exception:
                return 0

        head = LL(act)
        head.setOrientation(0)
        head.setGravity(16)
        head.setPadding(dp(20), 0, dp(8), 0)
        head.addView(self._text(strings("speed") + " / " + strings("pitch"), 18, self.c_text, bold=True, single=True),
                     LP(0, -2, 1.0))

        def do_reset():
            p._pb_store(speed=1.0)
            p._pb_store(pitch=0)
            apply_pb()
            sync()
        with tolerated():
            rb = self._glyph_icon(("msg_reset", "msg_retry", "msg_refresh"), self.c_sub, pad=8)
            rb.setContentDescription(strings("reset_to_default"))
            rb.setOnClickListener(self.Click(lambda v: do_reset()))
            self._press_fx(rb)
            head.addView(rb, LP(dp(40), dp(40)))
        root.addView(head, LP(-1, dp(44)))
        body = LL(act)
        body.setOrientation(1)
        body.setPadding(0, dp(8), 0, 0)
        sv = SV(act)
        sv.addView(body)
        root.addView(sv, LP(-1, -2))

        def s32(c):
            return ((int(c) & 0xFFFFFFFF) ^ 0x80000000) - 0x80000000

        def slider_item(title, icon, lo, hi, step, getter, fmt, apply, first, last):
            item = LL(act)
            item.setOrientation(1)
            item.setPadding(dp(16), dp(10), dp(16), dp(10))
            item.setBackground(self._group_bg(self.c_item, first, last))
            top = LL(act)
            top.setOrientation(0)
            top.setGravity(16)
            top.addView(_ic.view(self, icon, s32(self.c_sub), pad=0), LP(dp(24), dp(24)))
            tt = self._text(title, 16, self.c_text)
            tt.setPadding(dp(16), 0, 0, 0)
            top.addView(tt, LP(0, -2, 1.0))
            val = self._text("", 14, self.c_accent, bold=True, gravity=21)
            top.addView(val, LP(-2, -2))
            item.addView(top, LP(-1, dp(32)))
            sb = SeekBar(act)
            sb.setMax(int(round((hi - lo) / step)))
            with tolerated():
                layers = sb.getProgressDrawable()
                bgl = layers.findDrawableByLayerId(16908288)
                if bgl is not None:
                    bgl.mutate().setColorFilter(s32(_mix(self.c_item, self.c_sub, 0.35)), SRC_IN)
                fl = layers.findDrawableByLayerId(16908301)
                if fl is not None:
                    fl.mutate().setColorFilter(s32(self.c_accent), SRC_IN)
            with tolerated():
                th = sb.getThumb()
                if th is not None:
                    th.mutate().setColorFilter(s32(self.c_accent), SRC_IN)

            def paint():
                v = getter()
                sb.setProgress(int(round((v - lo) / step)))
                val.setText(fmt(v))

            def on_seek(kind, pr):
                if kind == "change":
                    v = round(lo + pr * step, 2)
                    val.setText(fmt(v))
                    apply(v)
                elif kind == "stop":
                    apply_pb()
                    sync()
            sb.setOnSeekBarChangeListener(_seek_proxy()(on_seek))
            sl = LP(-1, dp(36))
            sl.setMargins(-dp(8), dp(2), -dp(8), 0)
            item.addView(sb, sl)
            refreshers.append(paint)
            paint()
            lp = LP(-1, -2)
            lp.setMargins(dp(12), dp(10) if first else dp(2), dp(12), 0)
            body.addView(item, lp)

        slider_item(strings("speed"), "speed", 0.5, 2.0, 0.05, get_speed, lambda v: "%g\u00d7" % round(v, 2),
                    lambda v: p._pb_store(speed=round(float(v), 2)), True, False)
        slider_item(strings("pitch"), "pitch", -6, 6, 1, get_pitch,
                    lambda v: ("%+d st" % int(round(v))) if round(v) else strings("original"),
                    lambda v: p._pb_store(pitch=int(round(v))), False, True)
        wpx = _wide_px(act, 600)
        dlg.setContentView(root)
        dlg.setCanceledOnTouchOutside(True)
        win = dlg.getWindow()
        if win is not None:
            win.setBackgroundDrawable(CD(0))
            win.setLayout(wpx or -1, -2)
            win.setGravity(80)

        def sd_move(dy):
            root.setTranslationY(max(0.0, float(root.getTranslationY()) + dy))

        def sd_end(vel):
            ty, h = float(root.getTranslationY()), float(root.getHeight())
            if ty > h * 0.35 or (vel > 1200 and ty > 0):
                root.animate().translationY(h).setDuration(160).withEndAction(
                    self.Run(lambda: dlg.dismiss())).start()
            else:
                root.animate().translationY(0.0).setDuration(180).start()
        _attach_sheet_drag(self, dlg, lambda: [sv], lambda: 0, lambda: True,
                           lambda: float(root.getTranslationY()) > 0.5, lambda: None, sd_move, sd_end)
        dlg.show()
        with tolerated():
            win = dlg.getWindow()
            win.setLayout(wpx or -1, -2)
            win.setGravity(80)
