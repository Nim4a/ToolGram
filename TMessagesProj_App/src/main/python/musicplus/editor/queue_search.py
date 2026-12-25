from elyx import strings
from ..android import _cls
from ..compat import dynamic_proxy, jclass
from ..safe import tolerated

_MAX_HITS = 100


class _QueueEditorQSearch:
    """Search bar for the Queue tab, same look as the Library search; filters the current queue by
    title/artist and swaps the queue list for the matching rows while a query is typed."""

    _qs_active = False
    _qs_query = ""
    _qs_gen = 0
    _qs_suppress = False
    _qs_sig = None

    def _build_queue_search(self, outer):
        LL = jclass("android.widget.LinearLayout")
        editor = self
        bar = LL(self.act)
        bar.setOrientation(0)
        bar.setGravity(16)
        bar.setPadding(self.dp(10), 0, self.dp(6), 0)
        bg = _cls("android.graphics.drawable.GradientDrawable")()
        bg.setColor(self.c_item)
        bg.setCornerRadius(float(self.dp(12)))
        bar.setBackground(bg)
        bar.setVisibility(8)
        bar.addView(self._glyph_icon(("msg_search", "ic_ab_search", "msg2_search"), self.c_sub, pad=5, size=20),
                    self.LP(self.dp(34), self.dp(44)))
        inp = _cls("android.widget.EditText")(self.act)
        inp.setSingleLine(True)
        inp.setTextSize(16)
        inp.setTextColor(self.c_text)
        inp.setHintTextColor(self.c_sub)
        inp.setHint(strings("search_queue"))
        inp.setPadding(self.dp(4), 0, self.dp(4), 0)
        inp.setBackgroundColor(0)
        inp.setImeOptions(3)
        bar.addView(inp, self.LP(0, self.dp(48), 1.0))
        clear = self._glyph_icon(("msg_close", "ic_close_white", "msg_cancel"), self.c_sub, pad=8, size=18)
        clear.setContentDescription(strings("clear_queue_search"))
        clear.setOnClickListener(self.Click(lambda v: self._set_queue_search(False)))
        bar.addView(clear, self.LP(self.dp(38), self.dp(44)))
        lp = self.LP(-1, self.dp(48))
        lp.setMargins(self.dp(2), self.dp(8), self.dp(2), self.dp(4))
        TextWatcher = _cls("android.text.TextWatcher")

        class QueueSearchWatcher(dynamic_proxy(TextWatcher)):
            def __init__(self):
                super().__init__()
            def beforeTextChanged(self, s, start, count, after):
                pass
            def onTextChanged(self, s, start, before, count):
                with tolerated():
                    if editor._qs_suppress:
                        return
                    q = str(s or "")
                    editor._qs_gen += 1
                    gen = editor._qs_gen
                    def apply():
                        with tolerated():
                            if gen == editor._qs_gen and q != editor._qs_query:
                                editor._qs_query = q
                                editor._qs_render()
                    editor.handler.postDelayed(editor.Run(apply), 250)
            def afterTextChanged(self, s):
                pass
        self._qs_watcher = QueueSearchWatcher()
        inp.addTextChangedListener(self._qs_watcher)
        self.q_search_bar, self.q_search_input = bar, inp
        self.q_results = LL(self.act)
        self.q_results.setOrientation(1)
        self.q_results.setPadding(0, self.dp(2), 0, self.dp(14))
        self.q_results.setVisibility(8)
        outer.addView(bar, 0, lp)
        outer.addView(self.q_results, 2, self.LP(-1, -2))

    def _toggle_queue_search(self):
        with tolerated():
            if getattr(self, "q_search_bar", None) is None:
                return
            self._set_queue_search(not self._qs_active, focus=True)

    def _set_queue_search(self, on, focus=False):
        self._qs_active = bool(on)
        if not on:
            self._qs_suppress = True
            self._qs_gen += 1
            self._qs_query = ""
            with tolerated():
                self.q_search_input.setText("")
            self._qs_suppress = False
        with tolerated():
            self.q_search_bar.setVisibility(0 if on else 8)
        self._update_library_search_button()
        with tolerated():
            imm = self.act.getSystemService("input_method")
            if on and focus:
                self.scroll.scrollTo(0, 0)
                self.q_search_input.requestFocus()
                self.handler.postDelayed(self.Run(lambda: imm.showSoftInput(self.q_search_input, 0)), 100)
            elif not on:
                imm.hideSoftInputFromWindow(self.q_search_input.getWindowToken(), 0)
        self._qs_render()

    def _qs_sync(self):
        """Queue changed underneath an open search: rebuild the matches."""
        with tolerated():
            if self._qs_active and self._qs_query.strip() and self._qs_sig != self._qs_signature():
                self._qs_render()

    def _qs_signature(self):
        return (self._qs_query.strip().casefold(), hash(tuple(self.keys)))

    def _qs_render(self):
        q = self._qs_query.strip().casefold()
        show = self._qs_active and bool(q)
        self.container.setVisibility(8 if show else 0)
        self.q_results.setVisibility(0 if show else 8)
        self.q_results.removeAllViews()
        self._qs_sig = self._qs_signature() if show else None
        if not show:
            return
        toks = q.split()
        hits = []
        for m in self.items:
            with tolerated():
                hay = (str(self._title_of(m)) + " " + str(self._author_of(m))).casefold()
                if all(t in hay for t in toks):
                    hits.append(m)
                    if len(hits) >= _MAX_HITS:
                        break
        old_box, saved = self.lib_box, dict(self.lib_track_rows)
        self.lib_box = self.q_results
        try:
            if not hits:
                self._lib_empty_state(strings("no_queue_results", self._qs_query.strip()), 160)
            n = len(hits)
            for i, m in enumerate(hits):
                self._lib_track_row(
                    m, self.p._lib_track(m), (lambda m=m: self._row_click(m)),
                    (lambda m=m: self._track_menu(m, True)), i == 0, i == n - 1, selectable=False)
        finally:
            self.lib_box = old_box
            self.lib_track_rows.clear()
            self.lib_track_rows.update(saved)
        self.handler.postDelayed(self.Run(self._lib_load_covers), 30)
