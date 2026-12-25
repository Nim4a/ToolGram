from elyx import strings
from ..android import _cls, _mix, _seek_proxy
from ..safe import tolerated


class _QueueEditorPlayerPopups:
    """Small cards over the fullscreen player: shuffle / reverse / repeat in one place, and speed + pitch."""

    def _pp_card(self, title):
        act, dp, LP = self.act, self.dp, self.LP
        LL = _cls("android.widget.LinearLayout")
        Dialog = _cls("android.app.Dialog")
        CD = _cls("android.graphics.drawable.ColorDrawable")
        dlg = Dialog(act)
        dlg.requestWindowFeature(1)
        root = LL(act)
        root.setOrientation(1)
        root.setPadding(dp(18), dp(16), dp(18), dp(16))
        root.setBackground(self._lyr_full_round(self.c_bg, dp(24)))
        if title:
            root.addView(self._text(title, 17, self.c_text, bold=True), LP(-1, -2))
        dlg.setContentView(root)
        dlg.setCanceledOnTouchOutside(True)
        win = dlg.getWindow()
        if win is not None:
            win.setBackgroundDrawable(CD(0))
            w = min(dp(340), int(act.getResources().getDisplayMetrics().widthPixels) - dp(32))
            win.setLayout(w, -2)
            win.setGravity(17)
        return dlg, root

    def _pp_refresh_player(self):
        st = getattr(self, "_lyr_full", None)
        if st:
            st["qstate"] = None
            with tolerated():
                self._lyr_full_pill_state()

    # ---------- shuffle / reverse / repeat: Telegram's popup, opened right above the button ----------
    def _sk_loop_popup(self, anchor):
        p, dp, LP, act = self.p, self.dp, self.LP, self.act
        LL = _cls("android.widget.LinearLayout")
        PW = _cls("android.widget.PopupWindow")
        CD = _cls("android.graphics.drawable.ColorDrawable")
        MS = _cls("android.view.View$MeasureSpec")
        sh, rv = p._read_order()
        rv = bool(rv and not sh)
        mode = self._repeat_mode()
        box = {}

        def done():
            with tolerated():
                box["pw"].dismiss()
            self._pp_refresh_player()

        def set_rep(m):
            with tolerated():
                self._sc().setRepeatMode(int(m))
            done()

        def toggle_shuf():
            with tolerated():
                p._disable_shuffle() if sh else p._enable_shuffle()
            done()

        def toggle_rev():
            with tolerated():
                p._disable_shuffle() if rv else p._enable_reverse()
            done()
        rows = (
            (strings("repeat_one"), ("player_new_repeatone",), mode == 2, lambda: set_rep(0 if mode == 2 else 2)),
            (strings("repeat_all"), ("player_new_repeatall", "player_new_repeat_off"), mode == 1,
             lambda: set_rep(0 if mode == 1 else 1)),
            (strings("shuffle"), ("player_new_shuffle", "player_shuffle", "msg_shuffle"), bool(sh), toggle_shuf),
            (strings("reverse_order"), ("player_new_order", "player_reverse"), rv, toggle_rev),
        )
        card = LL(act)
        card.setOrientation(1)
        card.setPadding(0, dp(8), 0, dp(8))
        card.setBackground(self._lyr_full_round(_mix(self.c_bg, self.c_text, 0.07), dp(18)))
        for label, names, on, fn in rows:
            row = LL(act)
            row.setOrientation(0)
            row.setGravity(16)
            row.setPadding(dp(20), 0, dp(28), 0)
            tint = self.c_accent if on else self.c_text
            row.addView(self._glyph_icon(names, tint, pad=0), LP(dp(24), dp(24)))
            tv = self._text(label, 16, tint, bold=True, single=True)
            tv.setPadding(dp(18), 0, 0, 0)
            row.addView(tv, LP(-2, -2))
            row.setOnClickListener(self.Click(lambda v, f=fn: f()))
            card.addView(row, LP(-2, dp(52)))
        card.measure(MS.makeMeasureSpec(0, 0), MS.makeMeasureSpec(0, 0))
        ph = int(card.getMeasuredHeight())
        pw = PW(card, -2, -2, True)
        pw.setBackgroundDrawable(CD(0))
        pw.setOutsideTouchable(True)
        box["pw"] = pw
        pw.showAsDropDown(anchor, 0, -(int(anchor.getHeight()) + ph + dp(8)))

    # ---------- speed + pitch ----------
    def _pp_slider(self, root, title, lo, hi, step, getter, fmt, apply, final):
        act, dp, LP = self.act, self.dp, self.LP
        LL = _cls("android.widget.LinearLayout")
        SeekBar = _cls("android.widget.SeekBar")
        SRC_IN = _cls("android.graphics.PorterDuff$Mode").SRC_IN
        top = LL(act)
        top.setOrientation(0)
        top.setGravity(16)
        top.addView(self._text(title, 15, self.c_text, bold=True), LP(0, -2, 1.0))
        val = self._text("", 15, self.c_accent, bold=True, gravity=21)
        top.addView(val, LP(-2, -2))
        tlp = LP(-1, dp(32))
        tlp.setMargins(0, dp(14), 0, 0)
        root.addView(top, tlp)
        sb = SeekBar(act)
        sb.setMax(int(round((hi - lo) / step)))

        def s32(c):
            return ((int(c) & 0xFFFFFFFF) ^ 0x80000000) - 0x80000000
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
                v = lo + pr * step
                val.setText(fmt(v))
                apply(v)
            elif kind == "stop":
                final()
                self._pp_refresh_player()
        sb.setOnSeekBarChangeListener(_seek_proxy()(on_seek))
        slp = LP(-1, dp(36))
        slp.setMargins(-dp(8), dp(2), -dp(8), 0)
        root.addView(sb, slp)
        paint()
        return paint

    def _sk_speed_popup(self, anchor=None):
        """Speed and pitch: the same bottom sheet as the other playback menus, with just those two rows."""
        from ..speed_sheet import _SpeedSheet
        _SpeedSheet(self.p, self.act).show()
