from elyx import strings
from ..android import _cls
from ..safe import tolerated

# Action ids available per context. Settings store the index into these lists.
QUEUE_ACTIONS = ("none", "remove", "next", "like", "playlist", "select", "download", "menu")
LIB_ACTIONS = ("none", "next", "end", "like", "playlist", "select", "download", "menu", "play")
_LABELS = {
    "none": "swipe_act_none", "remove": "swipe_act_remove", "next": "play_next",
    "end": "swipe_act_end", "like": "swipe_act_like", "playlist": "swipe_act_playlist",
    "select": "select", "download": "download", "menu": "swipe_act_menu", "play": "swipe_act_play",
}
# setting key -> (actions, default index)
SWIPE_KEYS = {
    ("queue", "left"): ("swipe_queue_left", 1),
    ("queue", "right"): ("swipe_queue_right", 2),
    ("lib", "left"): ("swipe_lib_left", 3),
    ("lib", "right"): ("swipe_lib_right", 1),
}


def swipe_labels(ctx):
    acts = QUEUE_ACTIONS if ctx == "queue" else LIB_ACTIONS
    return [strings(_LABELS[a]) for a in acts]


def _signed(c):
    c = int(c) & 0xFFFFFFFF
    return c - 0x100000000 if c & 0x80000000 else c


class _QueueEditorSwipe:
    def _swipe_action(self, ctx, side):
        key, default = SWIPE_KEYS[(ctx, side)]
        acts = QUEUE_ACTIONS if ctx == "queue" else LIB_ACTIONS
        try:
            i = int(self.p.get_setting(key, default))
        except Exception:
            i = default
        return acts[i] if 0 <= i < len(acts) else "none"

    # Icon names match the ones the track menus use for the same actions.
    _SWIPE_ICONS = {
        "remove": ("msg_delete",),
        "next": ("ic_action_next", "msg_arrowright"),
        "end": ("msg_add",),
        "playlist": ("msg_add",),
        "select": ("msg_select", "msg_check_s", "checkbig"),
        "download": ("msg_download", "menu_download_24"),
        "menu": ("ic_ab_other", "msg_more", "ic_more_vert"),
        "play": ("ic_action_play", "msg_round_play_m"),
    }

    def _swipe_icon(self, aid, m):
        if aid == "like":
            like, active = self._like_res()
            return int(like if self.p._is_track_liked(m) else active)
        return int(self._res(*self._SWIPE_ICONS.get(aid, ())) or 0)

    def _swipe_attach(self, row, m, ctx, menu_cb=None, sel_cb=None, play_cb=None):
        if m is None:
            return
        if self._swipe_action(ctx, "left") == "none" and self._swipe_action(ctx, "right") == "none":
            return
        slop = float(self.dp(8))
        commit_px = float(self.dp(96))
        st = {"x0": 0.0, "y0": 0.0, "lx": 0.0, "lt": 0, "v": 0.0, "mode": 0, "dx": 0.0,
              "hit": False, "ov": None, "aid": None}

        def blocked():
            if getattr(self, "drag", None) is not None:
                return True
            if ctx == "queue":
                return bool(getattr(self, "sel_mode", False)) or bool(getattr(self, "queue_load_pending", False))
            return bool(getattr(self, "lib_sel_mode", False))

        def is_playing():
            return ctx == "queue" and self._key(m) == getattr(self, "playing_key", None)

        def ov_open(aid):
            ov_drop()
            with tolerated():
                ov = row.getParent().getOverlay()
                bg = _cls("android.graphics.drawable.GradientDrawable")()
                bg.setColor(_signed(int(self.c_red) if aid == "remove" else int(self.c_accent)))
                bg.setBounds(0, 0, 0, 0)
                ov.add(bg)
                icon = None
                rid = self._swipe_icon(aid, m)
                if rid:
                    icon = self.act.getResources().getDrawable(rid).mutate()
                    icon.setTint(-1)
                    icon.setAlpha(0)
                    ov.add(icon)
                st["ov"] = (ov, bg, icon)
                st["aid"] = aid

        def ov_drop():
            o = st["ov"]
            st["ov"] = None
            if o is not None:
                with tolerated():
                    o[0].remove(o[1])
                if o[2] is not None:
                    with tolerated():
                        o[0].remove(o[2])

        def paint(dx, full=False):
            o = st["ov"]
            if o is None:
                return
            with tolerated():
                _ov, bg, icon = o
                l, t, r, b = int(row.getLeft()), int(row.getTop()), int(row.getRight()), int(row.getBottom())
                if full:
                    bg.setBounds(l, t, r, b)
                elif dx > 0:
                    bg.setBounds(l, t, l + int(dx), b)
                else:
                    bg.setBounds(r + int(dx), t, r, b)
                if icon is not None:
                    ad = abs(dx)
                    size = int(self.dp(24) * (1.2 if ad >= commit_px else 1.0))
                    margin = float(self.dp(24))
                    cx_off = min(ad / 2.0, margin + size / 2.0)
                    cx = (l + cx_off) if dx > 0 else (r - cx_off)
                    cy = (t + b) / 2.0
                    icon.setBounds(int(cx - size / 2), int(cy - size / 2), int(cx + size / 2), int(cy + size / 2))
                    icon.setAlpha(int(255 * max(0.0, min(1.0, (ad - self.dp(16)) / float(self.dp(32))))))
                row.getParent().invalidate()

        def reset(animate=True):
            st["mode"] = 0
            st["hit"] = False
            if animate:
                with tolerated():
                    row.animate().translationX(0.0).setDuration(140).start()
                self.handler.postDelayed(self.Run(ov_drop), 170)
                # keep the strip shrinking with the row
                steps = 6
                dx0 = st["dx"]
                for i in range(1, steps + 1):
                    self.handler.postDelayed(
                        self.Run(lambda k=i: paint(dx0 * (1.0 - k / float(steps)))), int(140 * i / steps))
            else:
                ov_drop()
                with tolerated():
                    row.setTranslationX(0.0)

        def restore_row():
            with tolerated():
                row.setAlpha(1.0)
                row.setTranslationX(0.0)
            ov_drop()

        def commit(aid):
            if aid == "remove" and is_playing():
                reset(True)
                self.p._bulletin(strings("cant_remove_the_track_that_is"), error=True)
                return
            if aid == "remove":
                st["mode"] = 0
                paint(st["dx"], full=True)
                with tolerated():
                    row.animate().alpha(0.0).setDuration(140).start()
                self.handler.postDelayed(self.Run(lambda: run(aid)), 150)
            else:
                reset(True)
                self.handler.postDelayed(self.Run(lambda: run(aid)), 80)

        def run(aid):
            ok = True
            with tolerated():
                ok = self._swipe_do(aid, m, ctx, menu_cb, sel_cb, play_cb)
            if ok is False:
                restore_row()
            elif aid == "remove":
                ov_drop()

        def on_touch(v, e):
            a = int(e.getActionMasked())
            rx, ry = float(e.getRawX()), float(e.getRawY())
            t = int(e.getEventTime())
            if a == 0:
                st["x0"], st["y0"], st["lx"], st["lt"], st["v"], st["dx"] = rx, ry, rx, t, 0.0, 0.0
                st["mode"] = 0 if not blocked() else -1
                return False
            if st["mode"] == -1:
                return False
            if a == 2:
                dxr, dyr = rx - st["x0"], ry - st["y0"]
                if st["mode"] == 0:
                    if abs(dyr) > slop and abs(dyr) >= abs(dxr):
                        st["mode"] = -1
                        return False
                    if abs(dxr) > slop and abs(dxr) > abs(dyr) * 1.2:
                        aid = self._swipe_action(ctx, "left" if dxr < 0 else "right")
                        if aid == "none":
                            st["mode"] = -1
                            return False
                        st["mode"] = 1
                        self.sheet_lock = True
                        with tolerated():
                            v.getParent().requestDisallowInterceptTouchEvent(True)
                            v.cancelLongPress()
                            v.setPressed(False)
                        ov_open(aid)
                    else:
                        return False
                dxr = rx - st["x0"]
                aid = self._swipe_action(ctx, "left" if dxr < 0 else "right")
                if aid != st["aid"]:
                    if aid == "none":
                        dxr = 0.0
                    else:
                        ov_open(aid)
                dx = max(-row.getWidth() * 0.6, min(row.getWidth() * 0.6, dxr))
                st["dx"] = dx
                st["v"] = 0.5 * st["v"] + 0.5 * (rx - st["lx"]) / max(1, t - st["lt"]) * 1000.0
                st["lx"], st["lt"] = rx, t
                row.setTranslationX(dx)
                paint(dx)
                hit = abs(dx) >= commit_px
                if hit and not st["hit"]:
                    with tolerated():
                        v.performHapticFeedback(0)
                st["hit"] = hit
                return True
            if a in (1, 3):
                if st["mode"] != 1:
                    st["mode"] = 0
                    return False
                dx = st["dx"]
                aid = self._swipe_action(ctx, "left" if dx < 0 else "right")
                fast = abs(st["v"]) > self.dp(600) and (st["v"] < 0) == (dx < 0) and abs(dx) > slop * 3
                if a == 1 and aid != "none" and (abs(dx) >= commit_px or fast):
                    commit(aid)
                else:
                    reset(True)
                return True
            return st["mode"] == 1

        row.setOnTouchListener(self.Touch(on_touch))

    def _swipe_do(self, aid, m, ctx, menu_cb, sel_cb, play_cb):
        p = self.p
        if aid == "remove":
            if ctx == "queue":
                return self._remove(m)
        elif aid == "next":
            if ctx == "queue":
                self._row_action(p._queue_next, m)
            else:
                p._do_play_next(m)
        elif aid == "end":
            p._do_add_to_queue(m)
        elif aid == "like":
            on = p._toggle_track_liked(m)
            p._bulletin(strings("swipe_liked") if on else strings("swipe_unliked"))
            with tolerated():
                self._refresh_liked_icons()
        elif aid == "playlist":
            p._hero_add_to(self.act, m)[1]()
        elif aid == "select":
            if sel_cb is not None:
                sel_cb()
        elif aid == "download":
            p._download_tracks([m])
        elif aid == "menu":
            if menu_cb is not None:
                menu_cb()
        elif aid == "play":
            if play_cb is not None:
                play_cb()
