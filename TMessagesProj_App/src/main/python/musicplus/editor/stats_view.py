from elyx import strings
from ..android import _cls, _mix
from ..compat import jclass
from ..features.stats import RANGES
from ..safe import tolerated

_LIMIT = 10
_NICE_MIN = (1, 2, 5, 10, 15, 20, 30, 45, 60, 90, 120, 180, 240, 360, 480, 720, 960, 1440)
_STATS_GLYPH = ("msg_stats", "msg_statistic", "msg_channel", "files_music")


def _dur(ms):
    m = int(ms) // 60000
    return strings("stats_dur_hm", m // 60, m % 60) if m >= 60 else strings("n_min", m)


def _axis(ms):
    if ms < 60000:
        return "%ds" % (int(ms) // 1000)
    m = int(round(ms / 60000.0))
    if m < 60:
        return "%dm" % m
    h = m / 60.0
    return ("%dh" % h) if abs(h - round(h)) < 0.05 else ("%.1fh" % h)


def _nice_max(ms):
    need = max(1.0, ms / 60000.0)
    for c in _NICE_MIN:
        if c >= need:
            return c * 60000
    return int(-(-need // 60) * 60) * 60000


class _QueueEditorStats:
    """Listening stats: Library home card, Recently Played section and the full stats page."""

    # ---------- helpers ----------
    def _stats_resolve(self, tracks):
        """Known messages for tracks (None = not loaded); unknown ones are requested once, then re-render."""
        p = self.p
        known = self._lib_known(tracks)
        tried = p.__dict__.setdefault("_st_tried", set())
        miss = [r for r, m in zip(tracks, known) if m is None and (int(r["i"]), int(r["d"])) not in tried]
        if miss:
            tried.update((int(r["i"]), int(r["d"])) for r in miss)
            state = self.lib_state
            def done():
                with tolerated():
                    if self.lib_state == state and self.dialog.isShowing():
                        self._lib_render()
            with tolerated():
                p._resolver.request_tracks(miss, silent=True, on_done=done)
        return known

    def _stats_track_rows(self, tracks, queue, name, source, counts=None):
        known = self._stats_resolve(tracks)
        n = len(tracks)
        for i, (r, m) in enumerate(zip(tracks, known)):
            play = lambda r=r: self.p._lib_play(self.act, queue, "play", start=(int(r["i"]), int(r["d"])),
                                                name=name, source_key=source)
            self._lib_track_row(m, r, play,
                                lambda m=m, r=r: self._lib_track_menu(m, r, None, selectable=False,
                                                                      stats_remove=bool(counts)),
                                i == 0, i == n - 1, selectable=False,
                                count=(counts[i] if counts and i < len(counts) else None))

    def _lib_stats_remove(self, r):
        """Take a track out of the stats (e.g. a podcast that skewed them), with an Undo snackbar."""
        p = self.p
        snap = p._st_remove_track(r)
        if snap is None:
            return
        def restore():
            p._st_restore_track(snap)
            with tolerated():
                self._lib_render()
            return True
        with tolerated():
            self._lib_render()
        self._start_undo(snap, strings("removed_from_stats"), restore, strings("stats_restored"))

    def _stats_tiles(self, items):
        LL = jclass("android.widget.LinearLayout")
        GD = _cls("android.graphics.drawable.GradientDrawable")
        pad = self.dp(self.ROW_PAD_START)
        for r in range(0, len(items), 2):
            line = LL(self.act)
            line.setOrientation(0)
            line.setPadding(pad - self.dp(4), self.dp(4), pad - self.dp(4), self.dp(4))
            for title, value in items[r:r + 2]:
                tile = LL(self.act)
                tile.setOrientation(1)
                tile.setPadding(self.dp(14), self.dp(12), self.dp(14), self.dp(12))
                bg = GD()
                bg.setColor(self.c_item)
                bg.setCornerRadius(float(self.dp(14)))
                tile.setBackground(bg)
                tile.addView(self._text(title, 12, self.c_sub, single=True), self.LP(-1, -2))
                tile.addView(self._text(value, 20, self.c_text, bold=True, single=True), self.LP(-1, -2))
                tile.setContentDescription(str(title) + ": " + str(value))
                lp = self.LP(0, -2, 1.0)
                lp.setMargins(self.dp(4), 0, self.dp(4), 0)
                line.addView(tile, lp)
            if len(items[r:r + 2]) == 1:
                line.addView(self._text("", 1, self.c_sub), self.LP(0, 1, 1.0))
            self.lib_box.addView(line, self.LP(-1, -2))

    def _stats_chart(self, parent, vals, ticks, height_dp=110, sel=None, on_pick=None):
        """Bars with a Y axis (0 / half / max listening time) and light gridlines."""
        LL = jclass("android.widget.LinearLayout")
        FL = _cls("android.widget.FrameLayout")
        FLP = _cls("android.widget.FrameLayout$LayoutParams")
        GD = _cls("android.graphics.drawable.GradientDrawable")
        View = _cls("android.view.View")
        full = self.dp(height_dp)
        top = _nice_max(max(vals) if vals else 0)
        axis_w = self.dp(10 + 6 * max(len(_axis(top)), len(_axis(top // 2)), 2))
        grid = _mix(self.c_item, self.c_sub, 0.35)
        row = LL(self.act)
        row.setOrientation(0)
        ycol = FL(self.act)
        for ms, grav in ((top, 48), (top // 2, 16), (0, 80)):
            tv = self._text(_axis(ms), 10, self.c_sub, gravity=5)
            with tolerated():
                tv.setPadding(0, 0, self.dp(6), 0)
                tv.setHorizontallyScrolling(True)
            ycol.addView(tv, FLP(-1, -2, grav))
        row.addView(ycol, self.LP(axis_w, full))
        plot = FL(self.act)
        for grav, alpha in ((48, 0.5), (16, 0.35), (80, 0.9)):
            ln = View(self.act)
            ln.setBackgroundColor(grid)
            ln.setAlpha(alpha)
            plot.addView(ln, FLP(-1, max(1, self.dp(1)), grav))
        bars = LL(self.act)
        bars.setOrientation(0)
        bars.setGravity(80)
        n = len(vals)
        gap = self.dp(3 if n <= 12 else 1)
        last = n - 1
        for i, v in enumerate(vals):
            cell = FL(self.act)
            bar = View(self.act)
            b = GD()
            b.setCornerRadius(float(self.dp(5 if n <= 12 else 2)))
            b.setColor(self.c_accent)
            bar.setBackground(b)
            h = 0 if v <= 0 else max(self.dp(3), int(full * min(1.0, float(v) / top)))
            if i != (last if sel is None else sel):
                bar.setAlpha(0.45)
            blp = FLP(-1, h, 80)
            blp.setMargins(gap, 0, gap, 0)
            cell.addView(bar, blp)
            if on_pick is not None:
                cell.setOnClickListener(self.Click(lambda v, i=i: on_pick(i)))
                cell.setContentDescription(str(ticks.get(i, i + 1)))
            bars.addView(cell, self.LP(0, -1, 1.0))
        plot.addView(bars, FLP(-1, -1))
        row.addView(plot, self.LP(0, full, 1.0))
        parent.addView(row, self.LP(-1, full))
        labels = LL(self.act)
        labels.setOrientation(0)
        labels.addView(View(self.act), self.LP(axis_w, 1))
        cells = LL(self.act)
        cells.setOrientation(0)
        for i in range(n):
            tv = self._text(ticks.get(i, ""), 10, self.c_sub, gravity=17)
            with tolerated():
                tv.setHorizontallyScrolling(True)
                tv.setPadding(0, 0, 0, 0)
            cells.addView(tv, self.LP(0, -2, 1.0))
        labels.addView(cells, self.LP(0, -2, 1.0))
        lp = self.LP(-1, -2)
        lp.setMargins(0, self.dp(6), 0, 0)
        parent.addView(labels, lp)

    def _stats_artist(self, name):
        key = name.strip().casefold()
        for a in self._lib_artist_data().get("list", []):
            if str(a.get("k", "")).casefold() == key or str(a.get("n", "")).strip().casefold() == key:
                return a, True
        return {"k": key, "n": name}, False

    def _stats_chat_rows(self, rows):
        """Top chats by plays; only chats that are in the library (or friends) so every row opens."""
        p = self.p
        d = p._lib_data()
        items = []
        for did, n, ms in rows:
            c = next((c for c in d.get("chats", []) if int(c.get("d", 0)) == did and int(c.get("t", 0) or 0) == 0), None) \
                or next((c for c in d.get("chats", []) if int(c.get("d", 0)) == did), None)
            f = next((f for f in d.get("friends", []) if int(f.get("d", f.get("id", 0)) or 0) == did), None) if c is None else None
            if c is not None or f is not None:
                items.append((c, f, n, ms))
        if not items:
            return
        self._lib_label(strings("stats_top_chats"))
        for i, (c, f, n, ms) in enumerate(items):
            sub = strings("stats_row", n, _dur(ms))
            if c is not None:
                title, _tail = self._lib_saved_split(c)
                acc = self._lib_chat_account(c, p._chat_track_cache.get((c["d"], c["t"])))
                k = (c["d"], c["t"])
                self._lib_row(title, sub, lambda k=k: self._lib_go("chat", k), i == 0, i == len(items) - 1,
                              glyph=("msg_groups", "msg_discussion", "msg_channel"),
                              avatar_did=int(c["d"]), avatar_acc=acc,
                              long_cb=lambda k=k: self._lib_chat_menu(k),
                              description=strings("chat") + ": " + str(title))
            else:
                uid = int(f.get("d", f.get("id", 0)) or 0)
                self._lib_row(f.get("n", strings("profile")), sub, lambda u=uid: self._lib_go("friend", u),
                              i == 0, i == len(items) - 1,
                              glyph=("files_music", "msg_filled_data_music", "msg_music", "msg_media"),
                              avatar_did=uid, avatar_acc=int(f.get("a", 0) or 0),
                              long_cb=lambda u=uid: self._lib_friend_menu(u),
                              description=strings("friend") + ": " + str(f.get("n", "")))

    def _stats_artist_key(self, name):
        """Library key for a stats artist; adds it to the artist list first when the list hasn't picked it up yet."""
        a, inlib = self._stats_artist(name)
        if inlib:
            return str(a["k"]).casefold()
        return self._lib_ensure_artist(name)

    def _stats_artist_open(self, name):
        key = self._stats_artist_key(name)
        if key:
            self._lib_go("artist", key)

    def _stats_artist_menu(self, name):
        key = self._stats_artist_key(name)
        if key:
            self._lib_artist_menu(key)

    def _stats_artist_pin(self, name, a):
        key = self._stats_artist_key(name) or a["k"]
        self._lib_toggle_pin_artist(key, a["n"])

    # ---------- Library home: Recently Played ----------
    def _lib_recent_section(self):
        p = self.p
        rec = list(p._st_data().get("rec") or [])[:5]
        if not rec:
            return
        self._lib_label(strings("recently_played"))
        queue = list(p._st_data().get("rec") or [])
        self._stats_track_rows(rec, queue, strings("recently_played"), ("recent", None))

    # ---------- full page ----------
    # ---------- Library home: Listening stats card ----------
    def _lib_stats_section(self):
        p = self.p
        if not bool(p.get_setting("listening_stats", True)):
            return
        go = lambda: self._lib_go("stats")
        s = p._st_summary(7, 1)
        title = strings("listening_stats")
        if not s["plays"] and not s["ms"]:
            self._lib_row(title, strings("stats_empty"), go, True, True, glyph=_STATS_GLYPH,
                          description=title, top_margin_dp=8)
            return
        x = p._st_extra(7)
        # listened time sits on the right of the title row
        self._lib_row(title, strings("stats_this_week"), go, True, False, glyph=_STATS_GLYPH,
                      description=title, top_margin_dp=8, right_text=_dur(s["ms"]))
        LL = jclass("android.widget.LinearLayout")
        GD = _cls("android.graphics.drawable.GradientDrawable")
        body = LL(self.act)
        body.setOrientation(1)
        body.setPadding(self.dp(12), self.dp(12), self.dp(12), self.dp(14))
        body.setBackground(self._group_bg(_mix(self.c_item, self.c_sub, 0.06), False, True))
        tile_bg = _mix(self.c_item, self.c_accent, 0.12)

        def tile(parent, lab, val, big=False, weight=1.0, left_gap=0):
            t = LL(self.act)
            t.setOrientation(1)
            t.setPadding(self.dp(12), self.dp(10), self.dp(12), self.dp(10))
            g = GD()
            g.setColor(tile_bg)
            g.setCornerRadius(float(self.dp(12)))
            t.setBackground(g)
            t.addView(self._text(lab, 12, self.c_sub, bold=True, single=True), self.LP(-1, -2))
            t.addView(self._text(val, 20 if big else 18, self.c_text, bold=True, single=True), self.LP(-1, -2))
            tl = self.LP(0, -2, weight)
            tl.setMargins(self.dp(left_gap), 0, 0, 0)
            parent.addView(t, tl)
            return t

        cols = LL(self.act)
        cols.setOrientation(0)
        tile(cols, strings("stats_plays_total"), str(s["plays"]))
        tile(cols, strings("stats_avg_short"), _dur(x["avg_day_ms"]), left_gap=8)
        body.addView(cols, self.LP(-1, -2))
        if s["tracks"]:
            n, _ms, r = s["tracks"][0]
            top = LL(self.act)
            top.setOrientation(1)
            top.setPadding(self.dp(12), self.dp(10), self.dp(12), self.dp(10))
            g = GD()
            g.setColor(tile_bg)
            g.setCornerRadius(float(self.dp(12)))
            top.setBackground(g)
            top.addView(self._text(strings("stats_top_track"), 12, self.c_sub, bold=True, single=True), self.LP(-1, -2))
            top.addView(self._text(r.get("t") or "Audio", 16, self.c_text, bold=True, single=True), self.LP(-1, -2))
            sub = ((r.get("a") or "") + " \u2022 " if r.get("a") else "") + strings("stats_row", n, _dur(_ms))
            top.addView(self._text(sub, 13, self.c_sub, single=True), self.LP(-1, -2))
            tl = self.LP(-1, -2)
            tl.setMargins(0, self.dp(8), 0, 0)
            body.addView(top, tl)
        if any(x["vals"]):
            cl = LL(self.act)
            cl.setOrientation(1)
            cl.setPadding(self.dp(4), self.dp(12), self.dp(4), 0)
            self._stats_chart(cl, x["vals"], x["ticks"], height_dp=90)
            body.addView(cl, self.LP(-1, -2))
        body.setOnClickListener(self.Click(lambda v: go()))
        lp = self.LP(-1, -2)
        lp.setMargins(0, self.dp(2), 0, 0)
        self.lib_box.addView(body, lp)

    # ---------- full page ----------
    def _lib_stats_set_range(self, i):
        self.p._st_range = i
        self.p._st_sel = None
        self._lib_render()

    def _lib_stats_pick(self, i):
        """Tap a chart bar: show that day/month; tap it again to go back to the whole range."""
        p = self.p
        p._st_sel = None if p.__dict__.get("_st_sel") == i else i
        old_y = 0
        with tolerated():
            old_y = int(self.lib_sv.getScrollY())
        self._lib_render()
        with tolerated():
            self.handler.postDelayed(self.Run(lambda: self.lib_sv.scrollTo(0, old_y)), 50)

    def _lib_stats_view(self, ref=None):
        p = self.p
        ri = max(0, min(len(RANGES) - 1, int(p.__dict__.get("_st_range", 1))))
        name, days = RANGES[ri]
        x = p._st_extra(days)
        sel = p.__dict__.get("_st_sel")
        if sel is not None and not (0 <= sel < len(x["vals"])):
            sel = p._st_sel = None
        span = x["keys"][sel] if sel is not None else None
        s = p._st_summary(days, _LIMIT, span=span)
        head_meta = strings("stats_sub", s["plays"], _dur(s["ms"]))
        self._lib_detail_header(strings("listening_stats"), head_meta,
                                lambda: self._lib_go("home"), lambda: None)
        labels = (strings("stats_1d"), strings("stats_7d"), strings("stats_30d"),
                  strings("stats_365d"), strings("stats_all"))
        self._chip_row("stats_range", [{"title": t} for t in labels], ri, self._lib_stats_set_range,
                       fill=True, margins_dp=(14, 8, 14, 6))
        if sel is None and not s["plays"] and not s["ms"]:
            self._lib_empty_state(strings("stats_empty"))
            return
        peak = "%02d:00" % x["peak"] if x["peak"] is not None else "-"
        tiles = [
            (strings("stats_time"), _dur(s["ms"])),
            (strings("stats_plays"), str(s["plays"])),
            (strings("stats_unique"), str(s["unique"])),
            (strings("stats_artists_n"), str(s["n_artists"])),
        ]
        if span is None:
            tiles += [
                (strings("stats_avg_day"), _dur(x["avg_day_ms"])),
                (strings("stats_active"), strings("stats_days", x["active"])),
                (strings("stats_streak"), strings("stats_days", x["best"])),
                (strings("stats_peak"), peak),
            ]
        self._stats_tiles(tiles)
        if days and any(x["vals"]):
            self._lib_label(strings("stats_activity"))
            LL = jclass("android.widget.LinearLayout")
            card = LL(self.act)
            card.setOrientation(1)
            card.setPadding(self.dp(6), self.dp(16), self.dp(14), self.dp(12))
            card.setBackground(self._group_bg(self.c_item, True, True))
            self._stats_chart(card, x["vals"], x["ticks"], sel=sel, on_pick=self._lib_stats_pick)
            if sel is not None:
                info = x["names"][sel] + " \u00b7 " + _dur(x["vals"][sel])
                if span is not None:
                    info += " \u00b7 " + strings("stats_n_plays", s["plays"])
                shown = info + "  \u2715"  # tap the selection text to clear it
                tv = self._text(shown, 13, self.c_text, bold=True, gravity=17, single=True)
                with tolerated():
                    tv.setOnClickListener(self.Click(lambda v, i=sel: self._lib_stats_pick(i)))
                    tv.setContentDescription(info)
                    tv.setPadding(self.dp(16), self.dp(8), self.dp(16), self.dp(8))  # bigger touch target
                    SS = _cls("android.text.SpannableString")(shown)
                    a, b = len(shown) - 1, len(shown)
                    SS.setSpan(_cls("android.text.style.ForegroundColorSpan")(int(self.c_accent)), a, b, 33)
                    SS.setSpan(_cls("android.text.style.RelativeSizeSpan")(1.25), a, b, 33)
                    tv.setText(SS)
                tl = self.LP(-1, -2)
                tl.setMargins(0, self.dp(2), 0, 0)
                card.addView(tv, tl)
            else:
                tv = self._text(strings("stats_tap_bar"), 12, self.c_sub, gravity=17, single=True)
                tl = self.LP(-1, -2)
                tl.setMargins(0, self.dp(10), 0, 0)
                card.addView(tv, tl)
            self.lib_box.addView(card, self.LP(-1, -2))

        # top tracks: regular track rows (cover, like, context menu)
        queue = p._st_top_tracks(50, days)
        tracks = [r for _n, _m, r in s["tracks"]][:_LIMIT]
        if tracks:
            self._lib_label(strings("top_tracks"))
            self._stats_track_rows(tracks, queue, strings("most_played"), ("stats", name),
                                   counts=[(n, _m) for n, _m, _r in s["tracks"]][:_LIMIT])

        # top artists: profile photo, pin, long-press menu
        ents = []
        if s["artists"]:
            self._lib_label(strings("top_artists"))
            pinned = self._lib_pinned_artists()
            rows = s["artists"][:_LIMIT]
            for i, (nm, n, ms) in enumerate(rows):
                a, inlib = self._stats_artist(nm)
                ents.append(a)
                k = str(a["k"]).casefold()
                kw = {"pin": (a["k"] in pinned, lambda a=a, nm=nm: self._stats_artist_pin(nm, a)),
                      "long_cb": lambda nm=nm: self._stats_artist_menu(nm)}
                self._lib_row(nm, strings("stats_row", n, _dur(ms)),
                              lambda nm=nm: self._stats_artist_open(nm),
                              i == 0, i == len(rows) - 1,
                              tile_fn=lambda cd, a=a: self._lib_artist_photo(a, cd),
                              description=(strings("artist") + ": ") + nm, **kw)

        # top chats
        if s.get("chats"):
            self._stats_chat_rows(s["chats"][:_LIMIT])

        # top albums: cover art
        if s["albums"]:
            self._lib_label(strings("top_albums"))
            rows = s["albums"][:_LIMIT]
            for i, (alb, art_name, n, a) in enumerate(rows):
                def open_album(a=a, alb=alb):
                    self.__dict__.setdefault("lib_album_sel", {})[a["k"]] = alb
                    self._lib_go("artist", str(a.get("k", "")).casefold())
                self._lib_row(alb, strings("stats_album_row", n, art_name), open_album,
                              i == 0, i == len(rows) - 1,
                              tile_fn=lambda cd, a=a, alb=alb: self._lib_album_tile(a, alb),
                              description=(strings("album") + ": ") + alb)

        with tolerated():
            self._lib_artist_images([a for a in ents if a["k"] not in p.__dict__.get("_artist_bmp", {})])
