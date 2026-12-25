import time

from ..compat import jarray, jclass, jfloat
from ..android import _cls, _mix, _wide_px
from ..features import cta as _cta
from ..safe import tolerated
from elyx import strings


class _QueueEditorCta:
    pass

    _cta_view = None
    _cta_id = None
    _cta_checks = 0
    _cta_t0 = 0.0
    _cta_done_session = False
    _cta_check_run = None
    _cta_hide_run = None



    def _cta_arm(self):
        pass
        with tolerated():
            self.p._cta_note_open()
        self._cta_t0 = time.monotonic()
        self._cta_checks = 0
        self._cta_done_session = False
        with tolerated():
            if self.p._cta_pick() is None:
                return
        self._cta_schedule(_cta.DWELL_S * 1000)

    def _cta_schedule(self, ms):
        self._cta_cancel_check()
        self._cta_check_run = self.Run(self._cta_check)
        with tolerated():
            self.handler.postDelayed(self._cta_check_run, int(ms))

    def _cta_cancel_check(self):
        r = self._cta_check_run
        self._cta_check_run = None
        if r is not None:
            with tolerated():
                self.handler.removeCallbacks(r)

    def _cta_calm(self):
        pass
        if self._cta_view is not None or self._cta_done_session or self._closing:
            return False
        if self.tab != "queue" or self.sel_mode or self.drag is not None or self.sheet_lock:
            return False
        if self.queue_load_pending or self.__dict__.get("_queue_loading") is not None \
                or self.__dict__.get("_placeholder") is not None:
            return False
        if time.monotonic() - self._cta_t0 < _cta.DWELL_S:
            return False
        if time.monotonic() - float(getattr(self, "_last_scroll_change", 0.0)) < _cta.IDLE_S:
            return False
        if getattr(self, "undo_snap", None) is not None or getattr(self, "undo_bulletin", None) is not None:
            return False
        return True

    def _cta_check(self):
        self._cta_check_run = None
        if self._cta_view is not None or self._cta_done_session or self._closing:
            return
        self._cta_checks += 1
        cid = None
        with tolerated():
            cid = self.p._cta_pick()
        if cid is None:
            return
        if self._cta_calm():
            self._cta_show(cid)
        elif self._cta_checks < _cta.MAX_CHECKS:
            self._cta_schedule(_cta.RETRY_S * 1000)



    def _cta_icon(self, spec, size):
        dp = self.dp
        FL = _cls("android.widget.FrameLayout")
        FLP = _cls("android.widget.FrameLayout$LayoutParams")
        GD = _cls("android.graphics.drawable.GradientDrawable")
        box = FL(self.act)
        bg = GD()
        bg.setShape(1)
        bg.setColor(_mix(self.c_item, self.c_accent, 0.16))
        box.setBackground(bg)
        res = int(self._res(*spec["icons"]) or 0)
        if res:
            iv = _cls("android.widget.ImageView")(self.act)
            iv.setImageResource(res)
            iv.setColorFilter(self.c_accent)
            pad = dp(size * 0.24)
            iv.setPadding(pad, pad, pad, pad)
            box.addView(iv, FLP(-1, -1))
        else:
            box.addView(self._text(spec["glyph"], 18, self.c_accent, bold=True, gravity=17), FLP(-1, -1, 17))
        return box

    def _cta_button(self, text, primary, fn):
        dp = self.dp
        GD = _cls("android.graphics.drawable.GradientDrawable")
        tv = self._text(text, 13.5, self.c_text, bold=True, gravity=17, single=True)
        tv.setMinHeight(dp(36))
        tv.setPadding(dp(16 if primary else 10), 0, dp(16 if primary else 10), 0)
        if primary:
            bg = GD()
            bg.setCornerRadius(float(dp(18)))
            bg.setColor(self.c_accent)
            tv.setBackground(bg)
            tv.setTextColor(self._theme("key_featuredStickers_buttonText", -1))
        else:
            tv.setTextColor(self.c_sub)
        tv.setClickable(True)
        tv.setOnClickListener(self.Click(lambda v: fn()))

        def fx(v, e):
            a = int(e.getActionMasked())
            if a == 0:
                v.setAlpha(0.65)
            elif a in (1, 3):
                v.setAlpha(1.0)
            return False
        tv.setOnTouchListener(self.Touch(fx))
        return tv

    def _cta_show(self, cid):
        spec = _cta.CARDS[cid]
        dp = self.dp
        LL = _cls("android.widget.LinearLayout")
        FLP = _cls("android.widget.FrameLayout$LayoutParams")
        GD = _cls("android.graphics.drawable.GradientDrawable")
        st = self.p._cta_card(cid)
        repeat = int(st["shown"]) >= 1

        card = LL(self.act)
        card.setOrientation(1)
        card.setPadding(dp(14), dp(12), dp(6), dp(10))
        bg = GD()
        bg.setCornerRadius(float(dp(20)))
        bg.setColor(_mix(self.c_item, self.c_accent, 0.13))
        bg.setStroke(max(1, dp(1)), _mix(self.c_item, self.c_accent, 0.22))
        card.setBackground(bg)
        card.setClickable(True)
        with tolerated():
            card.setElevation(float(dp(12)))
        with tolerated():
            card.setAccessibilityLiveRegion(1)

        top = LL(self.act)
        top.setOrientation(0)
        top.setGravity(16)
        top.addView(self._cta_icon(spec, 40), self.LP(dp(40), dp(40)))
        col = LL(self.act)
        col.setOrientation(1)
        title = self._text(strings(spec["title"]), 15, self.c_text, bold=True, single=True)
        body = self._text(strings(spec["text"]), 13, self.c_sub)
        with tolerated():
            body.setMaxLines(3)
            body.setEllipsize(jclass("android.text.TextUtils$TruncateAt").END)
        col.addView(title, self.LP(-1, -2))
        col.addView(body, self.LP(-1, -2))
        clp = self.LP(0, -2, 1.0)
        clp.setMargins(dp(12), 0, dp(4), 0)
        top.addView(col, clp)
        close = self._icon(("ic_close_white", "msg_close"), 0, self.c_sub,
                           lambda: self._cta_dismiss("dismissed"), pad=12)
        with tolerated():
            close.setContentDescription(strings("close"))
        top.addView(close, self.LP(dp(44), dp(44)))
        card.addView(top, self.LP(-1, -2))

        row = LL(self.act)
        row.setOrientation(0)
        row.setGravity(16)
        row.addView(self._cta_button(strings(spec["action"]), True, lambda: self._cta_open(cid)),
                    self.LP(-2, dp(36)))
        if repeat:
            sp = self._cta_button(strings("cta_never"), False, lambda: self._cta_dismiss("never"))
            slp = self.LP(-2, dp(36))
            slp.setMargins(dp(6), 0, 0, 0)
            row.addView(sp, slp)
        rlp = self.LP(-2, -2)
        rlp.setMargins(dp(52), dp(8), 0, dp(2))
        card.addView(row, rlp)

        self._cta_attach_swipe(card)




        parent = None
        with tolerated():
            parent = self.root.getParent()
        if parent is None:
            parent = self.stage
            lp = FLP(-1, -2, 80)
            lp.setMargins(dp(8), 0, dp(8), dp(8))
        else:
            lp = FLP(-1, -2, 81)
            with tolerated():
                st, rt = self.stage, self.root
                left = int(rt.getLeft()) + int(st.getLeft()) + dp(8)
                right = int(parent.getWidth()) - (int(rt.getLeft()) + int(st.getRight())) + dp(8)
                bottom = int(parent.getHeight()) - (int(rt.getTop()) + int(st.getBottom())) + dp(8)
                lp.setMargins(max(0, left), 0, max(0, right), max(0, bottom))
        parent.addView(card, lp)
        self._cta_parent = parent
        self._cta_view = card
        self._cta_id = cid
        self.p._cta_record(cid, "shown")

        card.setAlpha(0.0)
        card.setTranslationY(float(dp(28)))
        with tolerated():
            card.animate().alpha(1.0).translationY(0.0).setDuration(280).setInterpolator(
                jclass("android.view.animation.DecelerateInterpolator")()).start()
        self._cta_hide_run = self.Run(lambda: self._cta_dismiss("ignored"))
        self.handler.postDelayed(self._cta_hide_run, _cta.AUTO_HIDE_S * 1000)

    def _cta_attach_swipe(self, card):
        dp = self.dp
        slop = float(dp(10))
        st = {"x": 0.0, "dx": 0.0, "drag": False}

        def touch(v, e):
            a = int(e.getActionMasked())
            if a == 0:
                st["x"], st["dx"], st["drag"] = float(e.getRawX()), 0.0, False
                self._cta_stop_autohide()
            elif a == 2:
                dx = float(e.getRawX()) - st["x"]
                if not st["drag"] and abs(dx) > slop:
                    st["drag"] = True
                    with tolerated():
                        v.getParent().requestDisallowInterceptTouchEvent(True)
                if st["drag"]:
                    st["dx"] = dx
                    w = max(1.0, float(v.getWidth()))
                    v.setTranslationX(dx)
                    v.setAlpha(max(0.2, 1.0 - abs(dx) / w))
                    return True
            elif a in (1, 3):
                if st["drag"]:
                    w = max(1.0, float(v.getWidth()))
                    if a == 1 and abs(st["dx"]) > w * 0.35:
                        self._cta_dismiss("dismissed", fly=1 if st["dx"] > 0 else -1)
                    else:
                        with tolerated():
                            v.animate().translationX(0.0).alpha(1.0).setDuration(160).start()
                    st["drag"] = False
                    return True
            return False
        card.setOnTouchListener(self.Touch(touch))



    def _cta_stop_autohide(self):
        r = self._cta_hide_run
        self._cta_hide_run = None
        if r is not None:
            with tolerated():
                self.handler.removeCallbacks(r)

    def _cta_remove(self, fly=0, animate=True):
        card = self._cta_view
        self._cta_view = None
        self._cta_stop_autohide()
        if card is None:
            return
        host = self.__dict__.pop("_cta_parent", None) or self.stage

        def gone():
            with tolerated():
                host.removeView(card)
        if not animate:
            gone()
            return
        with tolerated():
            a = card.animate().alpha(0.0).setDuration(180)
            if fly:
                a = a.translationX(float(fly * card.getWidth()))
            else:
                a = a.translationY(float(self.dp(18)))
            a.withEndAction(self.Run(gone)).start()
            return
        gone()

    def _cta_dismiss(self, event, fly=0):
        cid = self._cta_id
        if self._cta_view is None or cid is None:
            return
        self._cta_id = None
        self._cta_done_session = True
        self._cta_remove(fly=fly)
        with tolerated():
            self.p._cta_record(cid, event)

    def _cta_open(self, cid):
        if self._cta_view is None:
            return
        self._cta_id = None
        self._cta_done_session = True
        self._cta_remove()
        with tolerated():
            self.p._cta_record(cid, "opened")
        url = _cta.CARDS[cid]["url"]()
        if cid == "donate":
            self._cta_donate_dialog()
        elif cid == "look":
            self.p._open_plugin_settings()
        elif url:
            self.p._open_link(url)

    def _cta_teardown(self):
        pass
        self._cta_cancel_check()
        cid = self._cta_id
        if self._cta_view is not None and cid is not None:
            self._cta_id = None
            with tolerated():
                self.p._cta_record(cid, "ignored")
        self._cta_remove(animate=False)

    def _cta_on_tab(self):
        if self.tab != "queue" and self._cta_view is not None:
            self._cta_teardown()
        elif self.tab == "queue" and not self._cta_done_session:
            with tolerated():
                if self.p._cta_pick() is not None:
                    self._cta_schedule(_cta.RETRY_S * 1000)



    def _cta_pill(self, text, primary, fn, h=48):
        dp = self.dp
        GD = _cls("android.graphics.drawable.GradientDrawable")
        tv = self._text(text, 15, self.c_accent, bold=True, gravity=17, single=True)
        bg = GD()
        bg.setCornerRadius(float(dp(h / 2)))
        if primary:
            bg.setColor(self.c_accent)
            tv.setTextColor(self._theme("key_featuredStickers_buttonText", -1))
        else:
            bg.setColor(_mix(self.c_bg, self.c_accent, 0.16))
        tv.setBackground(bg)
        tv.setMinHeight(dp(h))
        tv.setClickable(True)
        tv.setOnClickListener(self.Click(lambda v: fn(v)))

        def fx(v, e):
            a = int(e.getActionMasked())
            if a == 0:
                v.setAlpha(0.7)
            elif a in (1, 3):
                v.setAlpha(1.0)
            return False
        tv.setOnTouchListener(self.Touch(fx))
        return tv

    def _cta_copy_address(self):
        ok = False
        with tolerated():
            cm = self.act.getSystemService("clipboard")
            cm.setPrimaryClip(jclass("android.content.ClipData").newPlainText(
                "Gram address", _cta.DONATE_ADDRESS))
            ok = True
        return ok

    def _cta_donate_dialog(self):
        pass
        act, dp, LP = self.act, self.dp, self.LP
        LL = _cls("android.widget.LinearLayout")
        View = _cls("android.view.View")
        Dialog = _cls("android.app.Dialog")
        GD = _cls("android.graphics.drawable.GradientDrawable")
        CD = _cls("android.graphics.drawable.ColorDrawable")
        dlg = Dialog(act)
        dlg.requestWindowFeature(1)
        root = LL(act)
        root.setOrientation(1)
        root.setGravity(1)
        bg = GD()
        bg.setColor(self.c_bg)
        r = float(dp(20))
        bg.setCornerRadii(jarray(jfloat)([r, r, r, r, 0.0, 0.0, 0.0, 0.0]))
        root.setBackground(bg)
        root.setPadding(dp(22), dp(10), dp(22), dp(22))

        pill = View(act)
        pg = GD()
        pg.setColor(_mix(self.c_bg, self.c_sub, 0.5))
        pg.setCornerRadius(float(dp(2)))
        pill.setBackground(pg)
        root.addView(pill, LP(dp(36), dp(4)))

        icon = self._cta_icon(_cta.CARDS["donate"], 56)
        ilp = LP(dp(56), dp(56))
        ilp.setMargins(0, dp(18), 0, 0)
        root.addView(icon, ilp)

        title = self._text(strings("cta_donate_dialog_title"), 20, self.c_text, bold=True, gravity=17)
        tlp = LP(-1, -2)
        tlp.setMargins(0, dp(14), 0, 0)
        root.addView(title, tlp)

        body = self._text(strings("cta_donate_dialog_text"), 12.5, self.c_sub, gravity=17)
        with tolerated():
            body.setLineSpacing(0.0, 1.18)
        blp = LP(-1, -2)
        blp.setMargins(dp(2), dp(10), dp(2), 0)
        root.addView(body, blp)

        label = self._text(strings("cta_donate_address_label"), 11, self.c_sub, bold=True, gravity=17, single=True)
        llp = LP(-1, -2)
        llp.setMargins(0, dp(18), 0, dp(6))
        root.addView(label, llp)

        chip = self._text(_cta.DONATE_ADDRESS, 12.5, self.c_text, gravity=17)
        with tolerated():
            chip.setTypeface(jclass("android.graphics.Typeface").MONOSPACE)
        cbg = GD()
        cbg.setCornerRadius(float(dp(12)))
        cbg.setColor(_mix(self.c_bg, self.c_accent, 0.10))
        chip.setBackground(cbg)
        chip.setPadding(dp(12), dp(12), dp(12), dp(12))
        with tolerated():
            chip.setTextIsSelectable(False)
        root.addView(chip, LP(-1, -2))

        state = {"btn": None}

        def do_copy(v):
            if self._cta_copy_address():
                with tolerated():
                    state["btn"].setText(strings("cta_donate_copied_short"))
                self.p._bulletin(strings("cta_donate_copied"))
        def do_send(v):
            with tolerated():
                dlg.dismiss()
            self.p._open_link(_cta.DONATE_URL)

        chip.setClickable(True)
        chip.setOnClickListener(self.Click(do_copy))

        send = self._cta_pill(strings("cta_donate_send"), True, do_send)
        slp = LP(-1, dp(48))
        slp.setMargins(0, dp(18), 0, 0)
        root.addView(send, slp)
        copy = self._cta_pill(strings("cta_donate_copy"), False, do_copy)
        state["btn"] = copy
        clp = LP(-1, dp(48))
        clp.setMargins(0, dp(10), 0, 0)
        root.addView(copy, clp)

        hint = self._text(strings("cta_donate_hint"), 12, self.c_sub, gravity=17)
        hlp = LP(-1, -2)
        hlp.setMargins(dp(8), dp(14), dp(8), 0)
        root.addView(hint, hlp)

        dlg.setContentView(root)
        dlg.setCanceledOnTouchOutside(True)
        wpx = _wide_px(act, 600)
        with tolerated():
            win = dlg.getWindow()
            win.setBackgroundDrawable(CD(0))
            win.setLayout(wpx or -1, -2)
            win.setGravity(80)
        dlg.show()
        with tolerated():
            win = dlg.getWindow()
            win.setLayout(wpx or -1, -2)
            win.setGravity(80)
