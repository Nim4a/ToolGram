
from elyx import strings
from ..android import _cls
from ..compat import dynamic_proxy, jclass, jfloat
from ..lyrics import _lyr_is_rtl
from .. import lyrics_translate as _tr
from ..safe import tolerated
from . import vazir as _vz
from .lyrics_share import _with_alpha

_TR_CACHE_MAX = 24


def _fl(v):
    return jfloat(v) if jfloat is not None else float(v)


class _QueueEditorLyricsExtra:
    """Lyrics page extras: center alignment, line translation and search inside the lyrics."""

    lyr_tr = None
    lyr_tr_lang = None
    _lyr_tr_tok = 0
    _lyr_tr_h = None
    lyr_search_on = False
    lyr_hits = ()
    lyr_hit_pos = -1
    _lyr_hit_set = frozenset()
    _lyr_search_q = ""
    _lyr_search_gen = 0
    _lyr_search_quiet = False

    # ---------- center alignment ----------
    def _lyr_centered(self):
        try:
            return bool(self.p.get_setting("lyrics_center", False))
        except Exception:
            return False

    def _lyr_gravity(self, rtl):
        return 17 if self._lyr_centered() else (5 if rtl else 3)

    def _lyr_pad(self, tv, rtl, plain):
        side = self.dp(12)
        spare = 0 if plain else self.dp(24)  # room for the active line's scale-up
        v = self.dp(6 if plain else 10)
        if self._lyr_centered():
            tv.setPadding(side + spare // 2, v, side + spare // 2, v)
        else:
            tv.setPadding(side + (spare if rtl else 0), v, side + (0 if rtl else spare), v)

    def _lyr_toggle_center(self):
        self.p.set_setting("lyrics_center", not self._lyr_centered())
        self._lyr_realign()

    def _lyr_realign(self):
        data = self.lyr_data
        if not data:
            return
        plain = data["kind"] == "plain"
        for i, tv in enumerate(self.lyr_views):
            rtl = i < len(self.lyr_rtl) and bool(self.lyr_rtl[i])
            with tolerated():
                tv.setGravity(self._lyr_gravity(rtl))
                self._lyr_pad(tv, rtl, plain)
                if not plain:
                    self._lyr_level(i, self.lyr_active)
        with tolerated():
            foot = self.lyr_col.getChildAt(int(self.lyr_col.getChildCount()) - 1)
            foot.setGravity(17 if self._lyr_centered() else 3)
        with tolerated():
            from .. import lyrics_fx as _fx
            _fx.rebuild_later(self)
        self._lyr_tr_refresh_all()  # the translation line's alignment depends on it
        self.handler.postDelayed(self.Run(self._lyr_recenter), 140)

    def _lyr_recenter(self):
        with tolerated():
            if not self.lyr_free and 0 <= self.lyr_active < len(self.lyr_views):
                self._lyr_center(self.lyr_views[self.lyr_active])

    # ---------- translation ----------
    def _lyr_line_cs(self, i, cs):
        """The text shown for line i: the line itself, plus its translation as a smaller second paragraph."""
        tr = self.lyr_tr
        if not tr or not (0 <= i < len(tr)) or not tr[i]:
            return cs
        try:
            sb = _cls("android.text.SpannableStringBuilder")(cs)
            start = int(sb.length()) + 1
            sb.append("\n" + tr[i])
            end = int(sb.length())
            synced = bool(self.lyr_data) and self.lyr_data["kind"] != "plain"
            sb.setSpan(_cls("android.text.style.RelativeSizeSpan")(_fl(0.62 if synced else 0.84)), start, end, 33)
            with tolerated():
                # the active word-synced line keeps its base colour dim (words are painted one by one),
                # so give its translation the full text colour
                if synced and i == self.lyr_active and self.lyr_data["lines"][i]["w"]:
                    sb.setSpan(_cls("android.text.style.ForegroundColorSpan")(self._lyr_argb(self.lyr_ct)), start, end, 33)
            if _vz.has_arabic_script(tr[i]):  # Arabic / Persian (/ Urdu) translations use Vazirmatn like the lyrics
                with tolerated():
                    face = _vz.typeface(self.act, "bold" if synced else "regular")
                    if face is not None:
                        sb.setSpan(_cls("android.text.style.TypefaceSpan")(face), start, end, 33)
            line_rtl = i < len(self.lyr_rtl) and bool(self.lyr_rtl[i])
            if not self._lyr_centered() and _tr.is_rtl_lang(self.lyr_tr_lang) != line_rtl:
                Std = _cls("android.text.style.AlignmentSpan$Standard")
                Al = _cls("android.text.Layout$Alignment")
                sb.setSpan(Std(Al.ALIGN_OPPOSITE), start, end, 33)
            return sb
        except Exception:
            return cs

    def _lyr_line_plain(self, i):
        data = self.lyr_data
        l = data["lines"][i]
        return l["text"] or ("" if data["kind"] == "plain" else "\u266a")

    def _lyr_tr_refresh(self, i):
        data = self.lyr_data
        if not data or not (0 <= i < len(self.lyr_views)):
            return
        with tolerated():
            if i == self.lyr_active and data["lines"][i]["w"] and data["kind"] != "plain":
                self._lyr_paint_words(i, int(self.lyr_word))
                return
            self.lyr_views[i].setText(self._lyr_line_cs(i, self._lyr_line_plain(i)))

    def _lyr_tr_refresh_all(self):
        if self.lyr_tr is None:
            return
        for i in range(len(self.lyr_views)):
            self._lyr_tr_refresh(i)

    def _lyr_tr_lang_pref(self):
        """The one translation language, shared by every track ('' = off)."""
        with tolerated():
            return str(self.p.get_setting("lyrics_tr_global", "") or "")
        return ""

    def _lyr_tr_fail(self, partial=False):
        self.p._bulletin(strings("lyrics_translate_partial" if partial else "lyrics_translate_failed"), error=not partial)

    def _lyr_tr_label(self):
        lang = self._lyr_tr_lang_pref()
        return _tr.title_of(lang) if lang else ""

    def _lyr_tr_menu(self):
        cur = self._lyr_tr_lang_pref() or None
        listener = _tr.show_native_language_picker(
            self.act,
            strings("lyrics_translate_to"),
            strings("lyrics_translate_off"),
            cur,
            lambda code: self._lyr_tr_start(code),
            self._lyr_tr_clear,
            lambda tb: self._lyr_tr_fail(),
        )
        if listener is not None:
            self._lyr_tr_picker_cb = listener
            return

        from ..sheets import _ActionSheet
        opts = [(strings("lyrics_translate_off"), "", False, self._lyr_tr_clear,
                 "radio_on" if cur is None else "radio_off")]
        for code, title in _tr.languages():
            opts.append((title, "", False, (lambda c=code: self._lyr_tr_start(c)),
                         "radio_on" if code == cur else "radio_off"))
        _ActionSheet(self.p, self.act).show_sheet(strings("lyrics_translate_to"), self._title_of_key(), opts)

    def _lyr_tr_cancel(self):
        self._lyr_tr_tok += 1
        h, self._lyr_tr_h = self._lyr_tr_h, None
        if h is not None:
            h.cancel()

    def _lyr_tr_clear(self):
        self._lyr_tr_cancel()
        with tolerated():
            self.p.set_setting("lyrics_tr_global", "")
        if self.lyr_tr is not None:
            self.lyr_tr = None
            self.lyr_tr_lang = None
            for i in range(len(self.lyr_views)):
                self._lyr_tr_refresh(i)
            self.handler.postDelayed(self.Run(self._lyr_recenter), 140)
            if self.lyr_search_on:
                self._lyr_search_run(False)

    def _lyr_tr_after_apply(self):
        """New lyrics were laid out: apply the shared translation language (instant when cached)."""
        self.lyr_tr = None
        self._lyr_tr_cancel()
        lang = self._lyr_tr_lang_pref()
        if lang and self.lyr_data:
            self._lyr_tr_start(lang, quiet=True)

    def _lyr_tr_groups(self):
        groups = {}
        for i, l in enumerate(self.lyr_data["lines"]):
            t = (l["text"] or "").strip()
            if t and any(ch.isalpha() for ch in t):
                groups.setdefault(t, []).append(i)
        return groups

    def _lyr_tr_start(self, lang, quiet=False):
        try:
            self._lyr_tr_start_impl(lang, quiet)
        except Exception:
            self._lyr_tr_fail()

    def _lyr_tr_start_impl(self, lang, quiet=False):
        data, key = self.lyr_data, self.lyr_key
        if not data or key is None:
            return
        groups = self._lyr_tr_groups()
        uniq = list(groups)
        if not uniq:
            return
        self._lyr_tr_cancel()
        tok = self._lyr_tr_tok
        if not quiet:
            with tolerated():
                self.p.set_setting("lyrics_tr_global", lang)
        cache = self.p.__dict__.setdefault("_lyr_trc", {})
        ck = (lang, hash(tuple(uniq)))
        if ck in cache:
            self._lyr_tr_set(groups, cache[ck], lang)
            return
        online = True
        with tolerated():
            online = bool(self.p._net_ok())
        if not online:
            if not quiet:
                self.p._bulletin(strings("lyrics_search_offline"), error=True)
            return

        def done(results, err):
            if tok != self._lyr_tr_tok or self.lyr_data is not data or key != self.lyr_key:
                return
            try:
                results = list(results or [])
                got = sum(1 for r in results if r)
                if got:
                    if all(results) and not err:
                        cache[ck] = results
                        while len(cache) > _TR_CACHE_MAX:
                            cache.pop(next(iter(cache)), None)
                    self._lyr_tr_set(groups, results, lang)
                if err or got < len(uniq):
                    self._lyr_tr_fail(partial=bool(got))
            except Exception:
                self._lyr_tr_fail()

        self._lyr_tr_h = _tr.translate_texts(uniq, lang, done)

    def _lyr_tr_set(self, groups, results, lang):
        n = len(self.lyr_data["lines"])
        out = [None] * n
        applied = 0
        for (text, idxs), res in zip(groups.items(), results):
            res = (res or "").strip()
            if not res or res.casefold() == text.casefold():
                continue
            for i in idxs:
                out[i] = res
            applied += 1
        self.lyr_tr = out
        self.lyr_tr_lang = lang
        self._lyr_tr_refresh_all()
        self.handler.postDelayed(self.Run(self._lyr_recenter), 160)
        if self.lyr_search_on:
            self._lyr_search_run(False)
        return applied

    # ---------- search inside the lyrics ----------
    def _lyr_build_search(self, page, FLP):
        LL = jclass("android.widget.LinearLayout")
        dp = self.dp
        editor = self
        bar = LL(self.act)
        bar.setOrientation(0)
        bar.setGravity(16)
        bar.setPadding(dp(10), 0, dp(4), 0)
        bg = _cls("android.graphics.drawable.GradientDrawable")()
        bg.setColor(self.c_item)
        bg.setCornerRadius(float(dp(14)))
        bg.setStroke(dp(1), _with_alpha(self.c_text, 0x26))
        bar.setBackground(bg)
        with tolerated():
            bar.setElevation(float(dp(8)))
        bar.addView(self._glyph_icon(("msg_search", "ic_ab_search", "msg2_search"), self.c_sub, pad=5, size=20),
                    self.LP(dp(34), dp(44)))
        inp = _cls("android.widget.EditText")(self.act)
        inp.setSingleLine(True)
        inp.setTextSize(16)
        inp.setTextColor(self.c_text)
        inp.setHintTextColor(self.c_sub)
        inp.setHint(strings("lyrics_search_hint"))
        inp.setPadding(dp(4), 0, dp(4), 0)
        inp.setBackgroundColor(0)
        inp.setImeOptions(3)
        bar.addView(inp, self.LP(0, dp(48), 1.0))
        cnt = self._text("", 13, self.c_sub, bold=True, single=True)
        cnt.setPadding(dp(6), 0, dp(6), 0)
        bar.addView(cnt, self.LP(-2, -2))
        up = self._glyph_icon(("msg_go_up", "ic_ab_back"), self.c_text, pad=9, size=22)
        up.setContentDescription(strings("lyrics_search_prev"))
        up.setOnClickListener(self.Click(lambda v: self._lyr_search_step(-1)))
        bar.addView(up, self.LP(dp(38), dp(44)))
        dn = self._glyph_icon(("msg_go_down", "ic_ab_forward"), self.c_text, pad=9, size=22)
        dn.setContentDescription(strings("lyrics_search_next"))
        dn.setOnClickListener(self.Click(lambda v: self._lyr_search_step(1)))
        bar.addView(dn, self.LP(dp(38), dp(44)))
        close = self._glyph_icon(("msg_close", "ic_close_white", "msg_cancel"), self.c_sub, pad=8, size=18)
        close.setContentDescription(strings("close_lyrics_search"))
        close.setOnClickListener(self.Click(lambda v: self._lyr_search_set(False)))
        bar.addView(close, self.LP(dp(38), dp(44)))
        TextWatcher = _cls("android.text.TextWatcher")

        class LyricsSearchWatcher(dynamic_proxy(TextWatcher)):
            def __init__(self):
                super().__init__()

            def beforeTextChanged(self, s, start, count, after):
                pass

            def onTextChanged(self, s, start, before, count):
                with tolerated():
                    if editor._lyr_search_quiet:
                        return
                    q = str(s or "")
                    editor._lyr_search_gen += 1
                    gen = editor._lyr_search_gen

                    def apply():
                        with tolerated():
                            if gen == editor._lyr_search_gen and q != editor._lyr_search_q:
                                editor._lyr_search_q = q
                                editor._lyr_search_run(True)
                    editor.handler.postDelayed(editor.Run(apply), 220)

            def afterTextChanged(self, s):
                pass

        self._lyr_search_watcher = LyricsSearchWatcher()
        inp.addTextChangedListener(self._lyr_search_watcher)
        bar.setVisibility(8)
        lp = FLP(-1, -2, 49)
        lp.setMargins(dp(10), dp(8), dp(10), 0)
        page.addView(bar, lp)
        self.lyr_search_bar, self.lyr_search_input, self.lyr_search_cnt = bar, inp, cnt

    def _lyr_toggle_search(self):
        self._lyr_search_set(not self.lyr_search_on, focus=True)

    def _lyr_search_set(self, on, focus=False):
        on = bool(on)
        if on and not self.lyr_data and self.lyr_key is None:
            return
        was = self.lyr_search_on
        self.lyr_search_on = on
        with tolerated():
            self.lyr_search_bar.setVisibility(0 if on else 8)
        if on != was:
            self._lyr_reserve_search(on)
        if not on:
            self._lyr_search_quiet = True
            self._lyr_search_gen += 1
            self._lyr_search_q = ""
            with tolerated():
                self.lyr_search_input.setText("")
            self._lyr_search_quiet = False
            self._lyr_search_run(False)
            self.lyr_free = False
            self.lyr_last_user = 0.0
            with tolerated():
                imm = self.act.getSystemService("input_method")
                imm.hideSoftInputFromWindow(self.lyr_search_input.getWindowToken(), 0)
        elif focus:
            with tolerated():
                self.lyr_search_input.requestFocus()
                imm = self.act.getSystemService("input_method")
                self.handler.postDelayed(self.Run(lambda: imm.showSoftInput(self.lyr_search_input, 0)), 250)
        with tolerated():
            self._update_library_search_button()

    def _lyr_reserve_search(self, on):
        """The search bar floats over the page, so while it is open the list gets extra top padding the height of
        the bar: the first lyrics line is never hidden behind it. Centering accounts for it via _lyr_reserve."""
        extra = self.dp(40) if on else 0
        old = int(getattr(self, "_lyr_reserve", 0))
        if extra == old:
            return
        self._lyr_reserve = extra
        with tolerated():
            col, sv = self.lyr_col, self.lyr_sv
            col.setPadding(self.dp(8), self.dp(24) + extra, self.dp(8), self.dp(24))
            if int(sv.getScrollY()) > 0:  # keep what is on screen where it is
                d = extra - old
                sv.post(self.Run(lambda: sv.scrollBy(0, d)))

    def _lyr_hay(self, i):
        l = self.lyr_data["lines"][i]
        tr = self.lyr_tr[i] if self.lyr_tr and i < len(self.lyr_tr) and self.lyr_tr[i] else ""
        return ((l["text"] or "") + " " + tr).casefold()

    def _lyr_search_run(self, jump):
        """Recompute the matching lines for the current query; jump=True scrolls to the first one at or after
        the line that is playing."""
        old = set(self._lyr_hit_set)
        hits = []
        q = self._lyr_search_q.strip().casefold() if self.lyr_search_on else ""
        data = self.lyr_data
        if q and data:
            toks = q.split()
            for i in range(len(data["lines"])):
                if (data["lines"][i]["text"] or "").strip() and all(t in self._lyr_hay(i) for t in toks):
                    hits.append(i)
        self.lyr_hits = hits
        self._lyr_hit_set = frozenset(hits)
        pos = -1
        if hits:
            pos = 0
            if jump:
                base = max(0, self.lyr_active)
                pos = next((k for k, i in enumerate(hits) if i >= base), 0)
            else:
                prev = self.lyr_hit_pos
                pos = prev if 0 <= prev < len(hits) else 0
        self.lyr_hit_pos = pos
        for i in old | set(hits):
            self._lyr_search_paint(i)
        self._lyr_search_count()
        if jump and pos >= 0:
            self._lyr_search_go(pos)

    def _lyr_search_count(self):
        n = len(self.lyr_hits)
        with tolerated():
            if not self._lyr_search_q.strip():
                txt = ""
            elif n:
                txt = "%d/%d" % (self.lyr_hit_pos + 1, n)
            else:
                txt = strings("lyrics_search_none")
            self.lyr_search_cnt.setText(txt)

    def _lyr_search_step(self, d):
        n = len(self.lyr_hits)
        if not n:
            return
        old = self.lyr_hits[self.lyr_hit_pos] if 0 <= self.lyr_hit_pos < n else None
        self.lyr_hit_pos = (self.lyr_hit_pos + d) % n
        if old is not None:
            self._lyr_search_paint(old)
        self._lyr_search_go(self.lyr_hit_pos)

    def _lyr_search_go(self, pos):
        n = len(self.lyr_hits)
        if not (0 <= pos < n):
            return
        i = self.lyr_hits[pos]
        self.lyr_hit_pos = pos
        self._lyr_search_paint(i)
        self._lyr_search_count()
        self.lyr_free = True  # stay on the match instead of following playback
        self.lyr_last_user = 0.0
        self._lyr_cancel_anim()
        with tolerated():
            self._lyr_center(self.lyr_views[i])

    def _lyr_search_paint(self, i):
        views = self.lyr_views
        if not (0 <= i < len(views)):
            return
        tv = views[i]
        with tolerated():
            data = self.lyr_data
            if data and data["kind"] != "plain":  # matches (and only matches) drop the dimmed look
                self._lyr_level(i, self.lyr_active)
                if i != self.lyr_active and i not in self.__dict__.get("lyr_sel", ()) and not self._lyr_is_pers(i):
                    self._lyr_color(i, self.lyr_ct if i in self._lyr_hit_set else self._lyr_dim())
        with tolerated():
            if i in self._lyr_hit_set:
                cur = (0 <= self.lyr_hit_pos < len(self.lyr_hits) and self.lyr_hits[self.lyr_hit_pos] == i)
                bg = jclass("android.graphics.drawable.GradientDrawable")()
                bg.setCornerRadius(float(self.dp(14)))
                bg.setColor(_with_alpha(self.c_accent, 0x55 if cur else 0x22))
                tv.setBackground(bg)
            else:
                tv.setBackground(None)
