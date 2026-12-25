import json

from elyx import strings

from ..safe import tolerated


ALL_PATH, SMALL_PATH = "__all__", "__small__"  # same values as features.local_music

_ALL_ICONS = ("msg_list", "msg_playlist", "msg_music")
_RETRY_ICONS = ("msg_retry", "ic_refresh", "msg_reset")
_FOLDER_ICONS = ("files_folder", "msg_folders", "filter_folders", "menu_folders", "msg_openin", "msg_groups")


class _QueueEditorLibraryLocal:
    """Library > Local music: folders on the phone. Hold a folder to exclude it (its artists go with it)."""

    @staticmethod
    def _lib_local_secs(f):
        n = 0
        for r in f.get("tr", []):
            with tolerated():
                n += int(r[4])
        return n

    def _lib_local_mins(self, f):
        s = self._lib_local_secs(f)
        return max(1, int(round(s / 60.0))) if s else 0

    def _lib_local_order(self):
        try:
            raw = self.p.get_setting("local_order", "[]")
            v = json.loads(raw) if isinstance(raw, str) else raw
            return [str(x) for x in (v or [])]
        except Exception:
            return []

    def _lib_local_sorted(self, folders):
        p = self.p
        mode = p.get_setting("local_sort", "name")
        desc = bool(p.get_setting("local_desc", False))
        name = lambda f: str(f.get("n", "")).casefold()
        if mode == "manual":
            idx = {k: i for i, k in enumerate(self._lib_local_order())}
            return sorted(folders, key=lambda f: (idx.get(f["p"], 1 << 30), name(f)))
        if mode == "count":
            key = lambda f: (len(f.get("tr", [])), name(f))
        elif mode == "duration":
            key = lambda f: (self._lib_local_secs(f), name(f))
        else:
            key = name
        return sorted(folders, key=key, reverse=desc)

    def _lib_local_sort_menu(self):
        p = self.p

        def apply(mode, desc):
            p.set_setting("local_sort", mode)
            p.set_setting("local_desc", bool(desc))
            if mode == "manual":
                shown = self._lib_local_sorted(p._local_list_folders()[1])
                p.set_setting("local_order", json.dumps([f["p"] for f in shown]))
            self._lib_render()
        self._lib_sort_sheet(
            strings("local_sort_title"), strings("n_tracks", sum(len(f.get("tr", [])) for f in p._local_visible_folders())),
            [("name", strings("local_sort_name"), strings("local_sort_name_sub")),
             ("count", strings("track_count"), strings("number_of_tracks")),
             ("duration", strings("local_sort_duration"), strings("local_sort_duration_sub")),
             ("manual", strings("local_sort_custom"), strings("local_sort_custom_sub"))],
            apply, desc=bool(p.get_setting("local_desc", False)),
            current=lambda: p.get_setting("local_sort", "name"))

    def _lib_local_reorder(self, shown_keys):
        self.p.set_setting("local_order", json.dumps(shown_keys))
        self.p.set_setting("local_sort", "manual")

    def _lib_local_rescan(self):
        p = self.p
        p._bulletin(strings("local_scanning"))

        def done(n, nf, ok):
            p._bulletin(strings("local_scan_done", n, nf) if n else strings("local_none_found"), error=not ok)
            self._lib_render()
        p._local_scan(done)
        self._lib_render()

    def _lib_local_section(self):
        p = self.p
        if not p._local_enabled():
            self._lib_label(strings("local_music"))
            self._lib_row(strings("local_music_enable"), strings("local_music_enable_sub"),
                          lambda: p._local_consent(self.act, self._lib_render), True, True,
                          glyph=("msg_add",), description=strings("local_music_enable"))
            return
        allf, rest = p._local_list_folders()
        folders = ([allf] if allf is not None else []) + self._lib_local_sorted(rest)

        def meta(f):
            m = self._lib_tracks_meta(len(f["tr"]), self._lib_local_mins(f))
            return (strings("local_n_folders", f["nf"]) + " · " + m) if f.get("virtual") and f["p"] == SMALL_PATH else m
        tile = lambda f: (lambda cd: self._lib_tile_b(None, cd, None, None, _ALL_ICONS if f["p"] == ALL_PATH else _FOLDER_ICONS))
        go = lambda f: (lambda: self._lib_go("local", f["p"]))
        drag = lambda f: f["p"] != ALL_PATH
        self._lib_section(
            "local", strings("local_music"), folders,
            lambda f, first, last: self._lib_row(
                f["n"], meta(f), go(f), first, last, tile_fn=tile(f),
                reorder_type="local" if drag(f) else None, reorder_id=f["p"],
                long_cb=lambda f=f: self._lib_local_menu(f["p"]),
                description=(strings("local_music") + ": ") + f["n"]),
            lambda f, row: self._lib_playlist_card(
                f["n"], meta(f), go(f), row, icon_names=_ALL_ICONS if f["p"] == ALL_PATH else _FOLDER_ICONS,
                reorder=("local", f["p"]) if drag(f) else None, long_cb=lambda f=f: self._lib_local_menu(f["p"])),
            sort=self._lib_local_sort_menu, sort_desc=strings("local_sort_title"))
        busy = bool(p.__dict__.get("_local_busy"))
        self._lib_row(strings("local_scanning") if busy else strings("local_rescan"),
                      None if busy else strings("local_rescan_sub"),
                      (lambda: None) if busy else self._lib_local_rescan, True, True,
                      tile_fn=lambda cd: self._lib_tile_b(None, cd, None, None, _RETRY_ICONS),
                      description=strings("local_rescan"), top_margin_dp=8)
        if not folders:
            self._lib_empty_state(strings("local_none_found"), 128)

    def _lib_local_view(self, path):
        p, act = self.p, self.act
        folder = p._local_folder(path)
        if folder is None or path in p._local_excluded() or not p._local_enabled():
            self._lib_go("home")
            return
        self._lib_set_selection_context(("local", path))
        tracks = p._local_tracks(folder)
        name = folder["n"]
        src = ("local", path)
        chips_on = path in (ALL_PATH, SMALL_PATH)
        sels = self.__dict__.setdefault("lib_local_sel", {})
        real = (p._local_visible_folders() if path == ALL_PATH else p._local_small_folders()) if chips_on else []
        sel_path = sels.get(path) if chips_on else None
        if sel_path is not None and not any(f["p"] == sel_path for f in real):
            sel_path = sels[path] = None
        if sel_path is not None:
            sf = next(f for f in real if f["p"] == sel_path)
            tracks = p._local_tracks(sf)
            name, src = sf["n"], ("local", sel_path)
        for t in tracks:
            p._local_msg(t)
        msgs = self._lib_known(tracks)
        self._lib_detail_header(
            name, self._lib_tracks_meta(len(tracks), p._lib_minutes(tracks)),
            lambda: self._lib_go("home"), lambda: self._lib_local_menu(path))
        if chips_on and len(real) > 1:
            order = [None] + [f["p"] for f in real]

            def pick(i):
                sels[path] = order[i]
                self._lib_render()
            self._chip_row(("local", path), [{"title": strings("all")}] + [{"title": f["n"]} for f in real],
                           order.index(sel_path), pick)
        self._lib_detail_actions(
            lambda: p._lib_play(act, tracks, "play", name=name, source_key=src),
            lambda: p._lib_play(act, tracks, "play", shuffle=True, name=name, source_key=src))
        if not tracks:
            self._lib_empty_state(strings("local_none_found"))

        def row_at(i):
            t, m = tracks[i], msgs[i]
            if m is None:
                on_click = lambda: p._bulletin(strings("local_file_missing"), error=True)
                on_more = on_click
            else:
                on_click = lambda tt=t: p._lib_play(
                    act, tracks, "play", start=(tt["i"], tt["d"]), name=name, source_key=src)
                on_more = lambda mm=m, tt=t: self._lib_track_menu(mm, tt, None)
            return m, t, on_click, on_more
        self._lib_render_track_rows(len(tracks), row_at)

    def _lib_local_menu(self, path):
        p, act = self.p, self.act
        folder = p._local_folder(path)
        if folder is None:
            self._lib_go("home")
            return
        tracks = p._local_tracks(folder)
        msgs = [m for m in (p._local_msg(t) for t in tracks) if m is not None]
        name = folder["n"]
        src = ("local", path)

        def exclude():
            p._local_exclude_folder(path)
            self._lib_go("home")
            p._bulletin(strings("local_folder_excluded"))
        p._collection_sheet(
            act, name, strings("n_tracks", len(tracks)),
            lambda: p._lib_play_msgs(msgs, "next", name=name, source_key=src),
            lambda: p._lib_add_to_sheet(act, lambda cb: cb(list(msgs)), name, strings("n_tracks", len(msgs))),
            play=lambda: p._lib_play_msgs(msgs, "play", name=name, source_key=src),
            select=lambda: self._lib_select_all_menu(),
            select_disabled=not self._lib_on_page("local", path),
            exclude=lambda: p._exclude_from_queue(msgs, name),
            extras=[(strings("local_rescan"), strings("local_rescan_sub"), False, self._lib_local_rescan)],
            danger=[] if folder.get("virtual") else
            [(strings("local_exclude_folder"), strings("local_exclude_folder_sub"), True, exclude)])
