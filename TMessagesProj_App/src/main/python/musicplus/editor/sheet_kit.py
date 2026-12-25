import traceback

from elyx import strings
from ..android import _cls, _layoutchg_proxy, _mix, _viewlong_proxy
from ..safe import tolerated
from .. import icons as _ic
from .. import crashlog


class _QueueEditorSheetKit:
    """Builders for the fullscreen player's action row (shuffle / repeat beside the transport, speed, sleep,
    equalizer, crossfade, offline and lyrics) and the loop button."""

    ACTIONS = ("speed", "sleep", "eq", "crossfade", "offline", "lyrics", "settings")  # one shared round container
    FLANK = ("shuffle", "repeat")  # either side of prev / play / next

    # ---------- the player's action row ----------
    def _sk_actions_build(self, st):
        """A row of playback toggles under the transport controls; they stay visible when off."""
        act, dp, LP = self.act, self.dp, self.LP
        FLP = _cls("android.widget.FrameLayout$LayoutParams")
        FL, LL = _cls("android.widget.FrameLayout"), _cls("android.widget.LinearLayout")
        row = LL(act)
        row.setOrientation(0)
        row.setGravity(16)
        row.setPadding(dp(4), 0, dp(4), 0)
        st["acts"] = {}
        keys = list(self.FLANK) + [k for k in self.ACTIONS if self._sk_has(k)]
        labels = {"shuffle": strings("shuffle"), "repeat": strings("repeat"), "speed": strings("speed"),
                  "sleep": strings("sleep_timer"), "eq": strings("equalizer"),
                  "crossfade": strings("crossfade"), "offline": strings("offline_mode"),
                  "lyrics": strings("lyrics"), "settings": strings("fp_options")}
        for key in keys:
            cell = FL(act)
            cell.setContentDescription(labels[key])
            cell.setOnClickListener(self.Click(lambda v, k=key: self._sk_action_tap(k)))
            self._lyr_full_press(cell)
            chip = LL(act)
            chip.setOrientation(0)
            chip.setGravity(17)
            if key in self.FLANK:
                chip.setPadding(dp(8), 0, dp(8), 0)
                cell.addView(chip, FLP(-2, dp(48), 17))
            else:
                cell.addView(chip, FLP(dp(42), dp(42), 17))
            if key in ("speed", "sleep", "eq"):
                cell.setOnLongClickListener(_viewlong_proxy()(lambda v, k=key: (self._sk_action_long(k), True)[1]))
            if key in self.FLANK:  # shuffle / repeat live beside the transport, built by the caller
                cell.setMinimumWidth(dp(54))
            else:
                clp = LP(-2, dp(52))
                clp.setMargins(dp(1), 0, dp(1), 0)  # one more button: keep the pill inside a 360dp screen
                row.addView(cell, clp)
            st["acts"][key] = {"cell": cell, "chip": chip}
        st["arow"] = row
        return row

    def _sk_anchor(self, key):
        st = self._lyr_full
        ent = ((st or {}).get("acts") or {}).get(key)
        return ent["cell"] if ent else None

    def _sk_has(self, key):
        """Equalizer and crossfade only show when the player has them."""
        if key == "eq":
            return getattr(self.p, "_eq", None) is not None
        if key == "crossfade":
            return getattr(self.p, "_xf", None) is not None
        return True

    def _sk_add_to_playlist(self):
        _, pm = self._mini_playing()
        if pm is None:
            pm = self._ghost_track()
        if pm is None:
            self.p._bulletin(strings("nothing_is_playing"), error=True)
            return
        self.p._track_sheet(self.act, pm, [self.p._hero_add_to(
            self.act, pm, False, strings("add_this_track_to_a_playlist"))], editor=self)

    def _sk_action_long(self, key):
        """Hold: speed opens its speed + pitch card, sleep its duration menu, the equalizer its full sheet."""
        try:
            if key == "speed":
                self._sk_speed_popup(self._sk_anchor(key))
            elif key == "sleep":
                self._sleep_menu()
            else:
                from ..eq_sheet import _EqualizerSheet
                _EqualizerSheet(self.p, self.act).show()
        except Exception:
            crashlog.crumb("action hold " + str(key) + ": " + traceback.format_exc()[-200:])

    def _sk_loop_build(self, st):
        """One button for shuffle, reverse and repeat; its icon shows both states and a tap opens the card."""
        dp = self.dp
        LL = _cls("android.widget.LinearLayout")
        btn = LL(self.act)
        btn.setOrientation(0)
        btn.setGravity(17)
        btn.setOnClickListener(self.Click(lambda v: self._sk_loop_popup(v)))
        btn.setContentDescription(strings("shuffle") + " / " + strings("repeat"))
        self._lyr_full_press(btn)
        st["loopbtn"] = btn
        return btn

    def _sk_loop_refresh(self, st, state):
        pal = st.get("pal") or self._lyr_full_default_pal()
        A, dp, LP = self._lyr_argb, self.dp, self.LP
        btn = st.get("loopbtn")
        if btn is None:
            return
        on = bool(state["rep"] or state["shuf"] or state["rev"])
        tint = pal["acc"] if on else pal["sub"]
        btn.removeAllViews()
        btn.setBackground(self._lyr_full_round(_mix(pal["bg"], tint, 0.22 if on else 0.08), dp(22)))
        res = self._loop_order_res(state["rep"], state["shuf"], state["rev"]) if on else []
        if not res:
            res = [int(self._res("player_new_repeatall", "player_new_repeat_off") or 0)]
        size = dp(22 if len(res) == 1 else 17)
        IV = _cls("android.widget.ImageView")
        for r in res:
            if not r:
                continue
            iv = IV(self.act)
            iv.setImageResource(int(r))
            iv.setColorFilter(A(tint))
            btn.addView(iv, LP(size, size))

    def _sk_arow_lp(self):
        lp = self.LP(-2, self.dp(52))  # wraps its chips: a centred pill, not a full-width bar
        lp.setMargins(self.dp(4), self.dp(4), self.dp(4), self.dp(10))
        return lp

    def _sk_action_face(self, key, s):
        """(is on, kind, value) for one action button: kind 'i' = drawable id, 't' = text, 'e' = built-in icon."""
        if key == "shuffle":  # off -> shuffle -> reverse
            if s["rev"]:
                return True, "i", int(self._res("player_new_order", "player_reverse") or 0)
            return bool(s["shuf"]), "i", int(self._res("player_new_shuffle", "player_shuffle", "msg_shuffle") or 0)
        if key == "repeat":
            names = ("player_new_repeatone",) if s["rep"] == 2 else ("player_new_repeatall", "player_new_repeat_off")
            return bool(s["rep"]), "i", int(self._res(*names) or 0)
        if key == "speed":
            return bool(s["speed"] != 1.0 or s["pitch"]), "e", "speed"
        if key == "sleep":
            if s["sleep"] and s["sleep"] != "eot":
                return True, "t", s["sleep"]
            return bool(s["sleep"]), "i", int(self._res("msg_stories_timer", "msg_timer") or 0)
        if key == "eq":  # the settings-sliders drawable turned 90 degrees reads as an equalizer
            r = int(self._res("media_settings") or 0)
            return (bool(s["eq"]), "i", r) if r else (bool(s["eq"]), "e", "eq")
        if key == "crossfade":
            return bool(s["xf"]), "i", int(self._res("msg_blur_linear") or 0)
        if key == "offline":
            return bool(s["off"]), "i", int(self._res("menu_download_off_24", "msg_download") or 0)
        if key == "settings":
            r = int(self._res("video_settings") or 0)
            return (False, "i", r) if r else (False, "e", "settings")
        if key == "lyrics":  # lit while the lyrics page is open
            r = int(self._res("iv_text") or 0)
            return (s.get("page") == "lyrics", "i", r) if r else (s.get("page") == "lyrics", "e", "lyrics")
        return False, "t", ""

    def _sk_actions_refresh(self, st, state):
        pal = st.get("pal") or self._lyr_full_default_pal()
        A, dp, LP = self._lyr_argb, self.dp, self.LP
        IV = _cls("android.widget.ImageView")
        row = st.get("arow")
        if row is not None:
            row.setBackground(self._lyr_full_round(_mix(pal["bg"], pal["sub"], 0.16), dp(26)))
        for key, ent in (st.get("acts") or {}).items():
            on, kind, val = self._sk_action_face(key, state)
            tint = pal["acc"] if on else pal["sub"]
            chip = ent["chip"]
            chip.removeAllViews()
            chip.setBackground(None)  # on / off shows in the tint only
            if kind == "t" or (kind == "i" and not val):
                tv = self._text(val if kind == "t" else key[:1].upper(), 14, A(tint), bold=True, gravity=17, single=True)
                with tolerated():
                    tv.setIncludeFontPadding(False)  # no extra top/bottom space: the text centres like the icons do
                chip.addView(tv, LP(-2, -2))
                continue
            iv = IV(self.act)
            if kind == "e":
                iv.setImageBitmap(_ic.bitmap(val))
            else:
                iv.setImageResource(int(val))
                if key == "eq":
                    iv.setRotation(90.0)
            iv.setColorFilter(A(tint))
            isz = dp(28 if key in self.FLANK else 20)  # shuffle / repeat read bigger beside the transport
            chip.addView(iv, LP(isz, isz))

    def _sk_action_tap(self, key):
        p = self.p
        try:
            if key == "shuffle":
                shuf, rev = p._read_order()
                if shuf:
                    p._enable_reverse()
                elif rev:
                    p._disable_shuffle()
                else:
                    p._enable_shuffle()
            elif key == "repeat":
                self._sc().setRepeatMode((self._repeat_mode() + 1) % 3)
            elif key == "speed":
                self._sk_speed_popup(self._sk_anchor(key))  # the speed and pitch sliders
            elif key == "sleep":
                if p.sleep_status():  # running: a tap turns it off
                    p.sleep_cancel()
                else:
                    self._sleep_menu()
            elif key == "eq":
                from ..eq_sheet import _EqualizerSheet
                _EqualizerSheet(self.p, self.act).show()  # a tap opens the equalizer sheet
            elif key == "crossfade":
                self._crossfade_menu()
            elif key == "offline":
                self._offline_menu()
            elif key == "lyrics":
                self._lyr_full_toggle_lyrics()
            elif key == "settings":
                self._lyr_full_settings_menu()
        except Exception:
            crashlog.crumb("action " + str(key) + ": " + traceback.format_exc()[-200:])
            with tolerated():
                p._bulletin(strings("couldnt_do_that"), error=True)
        st = self._lyr_full
        if st:
            st["qstate"] = None
            with tolerated():
                self._lyr_full_pill_state()
