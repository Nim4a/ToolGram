import json
import random
import re
import threading
import time
from ..compat import find_class, jclass, run_on_ui_thread
from elyx import strings
from ..helpers import _pln
from ..helpers import _http_stream, _http_text
from ..android import _cls, _mix, _layoutchg_proxy
from ..stores import _LazyTracks, _ProgressiveChatTracks
from ..safe import tolerated
from .. import crashlog


class _QueueEditorLibraryExt:
    _ALBUM_SINGLES = "\u0001singles"
    _ALBUM_OTHER = "\u0001other"

    @staticmethod
    def _album_norm(title, artist=""):
        t = str(title or "").casefold().strip()
        an = re.sub(r"[\W_]+", "", str(artist or "").casefold())
        if an and " - " in t:
            head, tail = t.split(" - ", 1)
            if re.sub(r"[\W_]+", "", head) == an:
                t = tail
        t = re.sub(r"\s*[\(\[][^\)\]]*\b(?:feat|ft|featuring|with|prod|explicit|remaster(?:ed)?|bonus)\b[^\)\]]*[\)\]]", "", t)
        t = re.sub(r"\s+-\s+(?:\d{4}\s+)?remaster(?:ed)?.*$", "", t)
        t = re.sub(r"\s+(?:feat|ft)\.?\s.*$", "", t)
        return re.sub(r"[\W_]+", "", t)

    def _lib_itunes_albums(self, a, want):
        import urllib.parse
        q_ = urllib.parse.quote
        name = str(a.get("n") or "").strip()
        first = re.split(r"\s*(?:,|&|/|;|\bfeat\.?|\bft\.?|\bwith\b)\s*", name, flags=re.I)[0].strip() or name
        nn = lambda t: re.sub(r"[\W_]+", "", str(t).casefold())
        reached = False
        songs = []
        def get(url):
            return json.loads(_http_text(url)).get("results") or []
        aid = None
        for q in dict.fromkeys(x for x in (name, first) if x):
            try:
                res = get("https://itunes.apple.com/search?media=music&entity=musicArtist&limit=5&term=" + q_(q))
                reached = True
            except Exception:
                continue
            hit = next((r for r in res if nn(r.get("artistName", "")) == nn(q)), None)
            if hit and hit.get("artistId"):
                aid = hit["artistId"]
                break
        if aid:
            with tolerated():
                res = get(f"https://itunes.apple.com/lookup?id={aid}&entity=song&limit=200")
                reached = True
                songs += [r for r in res if r.get("wrapperType") == "track"]
        have = {self._album_norm(x.get("trackName"), name) for x in songs}
        for t, raw in [(t, r) for t, r in want.items() if t not in have][:60]:
            try:
                res = get("https://itunes.apple.com/search?media=music&entity=song&limit=10&term=" +
             q_(f"{first} {raw}"))
                reached = True
            except Exception:
                continue
            songs += [r for r in res if nn(first) and nn(first) in nn(r.get("artistName", ""))]
        if not reached:
            return None
        cands = {}
        for x in songs:
            t = self._album_norm(x.get("trackName"), name)
            cn = str(x.get("collectionName") or "").strip()
            if t in want and cn and x.get("collectionId"):
                cands.setdefault(t, {})[x["collectionId"]] = x
        def clean(n):
            n = re.sub(r"\s*[\(\[][^\)\]]*\b(?:deluxe|expanded|remaster(?:ed)?|international|bonus|"
          r"anniversary|special|edition|version)\b[^\)\]]*[\)\]]", "", n, flags=re.I)
            return re.sub(r"\s+", " ", n).strip() or n
        def rank(x):
            n = str(x.get("collectionName") or "")
            single = bool(re.search(r"-\s*(single|ep)\s*$", n, re.I))
            comp = bool(re.search(r"greatest hits|best of|\bhits\b|collection|compilation|essentials|"
          r"anthology|karaoke|tribute|\bsingles\b|playlist|sessions|b-sides|rarities",
          n, re.I))
            live = bool(re.search(r"\blive\b|unplugged|\bat the\b|in concert", n, re.I))
            tiny = int(x.get("trackCount") or 0) < 5
            return (comp, live, single, tiny, str(x.get("releaseDate") or "9999"), len(n))
        found = {}
        am, tn = a.setdefault("am", {}), a.setdefault("tn", {})
        for t, group in cands.items():
            best = min(group.values(), key=rank)
            cname = clean(str(best.get("collectionName")).strip())
            found[t] = cname
            with tolerated():
                if best.get("trackNumber"):
                    tn[t] = [int(best.get("discNumber") or 1), int(best["trackNumber"])]
                e = am.setdefault(cname, {})
                art = best.get("artworkUrl100")
                if art and not e.get("art"):
                    e["art"] = art.replace("100x100bb", "400x400bb")
                cnt = int(best.get("trackCount") or 0)
                if cnt and (not e.get("cnt") or cnt < e["cnt"]):
                    e["cnt"] = cnt
        return found

    def _lib_artist_albums(self, a, msgs):
        p = self.p
        if a.get("alv") != 3:
            a["al"], a["alv"], a["am"], a["tn"], a["nf"] = {}, 3, {}, {}, {}
            p.__dict__.setdefault("_album_tried", {}).pop(a["k"], None)
        cache = a.setdefault("al", {})
        titles = {}
        for m in msgs:
            titles[self._lib_key(m)] = (self._album_norm(self._title_of(m), a.get("n", "")), self._title_of(m))
        nf = a.setdefault("nf", {})
        now = time.time()
        tn = a.setdefault("tn", {})
        want = {t: raw for t, raw in titles.values()
       if t and (t not in cache or t not in tn) and now - nf.get(t, 0) > 2592000}
        k = a["k"]
        busy = p.__dict__.setdefault("_album_busy", set())
        tried = p.__dict__.setdefault("_album_tried", {}).setdefault(k, set())
        todo = {t: raw for t, raw in want.items() if t not in tried}
        if todo and k not in busy and p._net_ok():
            busy.add(k)
            tried.update(todo)
            def work():
                found = None
                with tolerated():
                    found = self._lib_itunes_albums(a, todo)
                def done():
                    busy.discard(k)
                    if found is not None:
                        hit = {t: found[t] for t in todo if found.get(t)}
                        for t in todo:
                            if t not in tn:
                                nf[t] = int(time.time())
                        cache.update({t: v for t, v in hit.items() if t not in cache})
                        p._lib_save()
                    with tolerated():
                        if self.dialog.isShowing() and self.lib_state == ("artist", k):
                            self._lib_render()
                run_on_ui_thread(done)
            threading.Thread(target=work, daemon=True).start()
        return {key: cache.get(t, "") for key, (t, _raw) in titles.items()}

    def _lib_album_tabs(self, a, msgs, dupes=(), natural=None):
        self.lib_album_missing = 0
        self.lib_dupe_info = None
        dupes = list(dupes or ())
        natural = list(natural or [])
        opened = self.__dict__.setdefault("lib_dupes_open", set())
        artist_name = a.get("n", "")
        def tkey_factory():
            tn = a.get("tn") or {}
            def tkey(m):
                v = tn.get(self._album_norm(self._title_of(m), artist_name))
                return (0, v[0], v[1]) if v else (1, 0, 0)
            return tkey
        def group_of(m):
            al = (a.get("al") or {}).get(self._album_norm(self._title_of(m), artist_name), "")
            if not al:
                return self._ALBUM_OTHER
            return self._ALBUM_SINGLES if al.lower().endswith("- single") else al
        def finish(sel, base, album_sorted=False):
            if not dupes:
                return base
            scope = (a["k"], sel)
            in_scope = [d for d in dupes if sel is None or group_of(d) == sel]
            if not in_scope:
                return base
            is_open = scope in opened
            self.lib_dupe_info = {"n": len(in_scope), "open": is_open, "scope": scope,
          "album": sel is not None and sel not in (self._ALBUM_SINGLES, self._ALBUM_OTHER)}
            if not is_open:
                return base
            full = [m for m in natural if sel is None or group_of(m) == sel]
            if album_sorted:
                full = sorted(full, key=tkey_factory())
            return full
        try:
            albums = self._lib_artist_albums(a, msgs)
            groups, order = {}, []
            for m in msgs:
                al = albums.get(self._lib_key(m), "")
                g = (self._ALBUM_SINGLES if al.lower().endswith("- single") else al) if al else self._ALBUM_OTHER
                if g not in groups:
                    order.append(g)
                groups.setdefault(g, []).append(m)
            real = [g for g in order if g not in (self._ALBUM_SINGLES, self._ALBUM_OTHER)]
            if not real or len(groups) < 2:
                return finish(None, msgs)
            real.sort(key=lambda g: -len(groups[g]))
            tail = [g for g in (self._ALBUM_SINGLES, self._ALBUM_OTHER) if g in groups]
            chips = [None] + real + tail
            sel_map = self.__dict__.setdefault("lib_album_sel", {})
            sel = sel_map.get(a["k"])
            if sel is not None and sel not in groups:
                sel = None
                sel_map.pop(a["k"], None)
            def pick(i):
                if chips[i] is None:
                    sel_map.pop(a["k"], None)
                else:
                    sel_map[a["k"]] = chips[i]
                self._lib_render()
            def chip(g):
                if g is None:
                    return {"title": strings("all"), "lead": None}
                title = (strings("singles") if g == self._ALBUM_SINGLES
             else strings("other") if g == self._ALBUM_OTHER else g)
                return {"title": title, "pad_l": 6, "max_w": 180, "lead_size": (self.dp(24), self.dp(24)),
             "lead_gap": 7,
             "lead": lambda sv, g=g: self._album_lead(a, g, groups[g][0], sv)}
            self._chip_row(("album", a["k"]), [chip(g) for g in chips],
          chips.index(sel), pick)
            if sel is not None:
                self.lib_filter_label = (strings("singles") if sel == self._ALBUM_SINGLES
             else strings("other") if sel == self._ALBUM_OTHER else sel)
            if sel is None:
                return finish(None, msgs)
            out = groups[sel]
            album_sorted = False
            if sel not in (self._ALBUM_SINGLES, self._ALBUM_OTHER):
                out = sorted(out, key=tkey_factory())
                album_sorted = True
                cnt = int(((a.get("am") or {}).get(sel) or {}).get("cnt") or 0)
                self.lib_album_missing = max(0, cnt - len(out)) if cnt else 0
            return finish(sel, out, album_sorted)
        except Exception:
            return msgs

    def _album_lead(self, a, album, first_msg, row, radius_dp=5, glyph_sp=11):
        base = self._album_cover_view(first_msg, radius_dp=radius_dp, glyph_sp=glyph_sp, row=row)
        with tolerated():
            url = ((a.get("am") or {}).get(album) or {}).get("art")
            if url:
                return self._album_itunes_cover_view(url, radius_dp, glyph_sp, base=base)
        return base

    def _album_itunes_cover_view(self, url, radius_dp=5, glyph_sp=11, base=None):
        FL = _cls("android.widget.FrameLayout")
        FLP = _cls("android.widget.FrameLayout$LayoutParams")
        GD = _cls("android.graphics.drawable.GradientDrawable")
        glyph = None
        if base is not None:
            cover = base
        else:
            cover = FL(self.act)
            cbg = GD()
            cbg.setColor(_mix(self.c_item, self.c_sub, 0.15))
            cbg.setCornerRadius(float(self.dp(radius_dp)))
            cover.setBackground(cbg)
            with tolerated():
                cover.setClipToOutline(True)
            glyph = self._glyph_icon(("files_music", "msg_filled_data_music", "msg_music", "msg_media"), self.c_sub, pad=max(2, int(glyph_sp * 0.3)), size=glyph_sp)
            cover.addView(glyph, FLP(-1, -1))
        iv = _cls("android.widget.ImageView")(self.act)
        iv.setScaleType(_cls("android.widget.ImageView$ScaleType").CENTER_CROP)
        cover.addView(iv, FLP(-1, -1))
        cache = self.p.__dict__.setdefault("_album_bmp", {})
        bmp = cache.get(url)
        if bmp is not None:
            iv.setImageBitmap(bmp)
            if glyph is not None:
                glyph.setVisibility(8)
            return cover
        def work():
            import os, hashlib
            with tolerated():
                BF = _cls("android.graphics.BitmapFactory")
                ctx = find_class("org.telegram.messenger.ApplicationLoader").applicationContext
                folder = os.path.join(str(ctx.getCacheDir().getAbsolutePath()), "smq_albums")
                os.makedirs(folder, exist_ok=True)
                path = os.path.join(folder, hashlib.md5(url.encode("utf-8")).hexdigest() + ".jpg")
                image = BF.decodeFile(path) if os.path.exists(path) else None
                if image is None:
                    stream = _http_stream(url)
                    try:
                        image = BF.decodeStream(stream)
                    finally:
                        stream.close()
                    if image is None:
                        return
                    with tolerated():
                        fos = jclass("java.io.FileOutputStream")(path)
                        image.compress(_cls("android.graphics.Bitmap$CompressFormat").JPEG, 85, fos)
                        fos.close()
                scaled = _cls("android.graphics.Bitmap").createScaledBitmap(image, 160, 160, True)
                if scaled is not image:
                    with tolerated():
                        image.recycle()
                cache[url] = scaled
                from ..helpers import mem_tight, trim_caches
                trim_caches(cache, keep=(20 if mem_tight() else 120))
                def show():
                    with tolerated():
                        iv.setImageBitmap(scaled)
                        if glyph is not None:
                            glyph.setVisibility(8)
                run_on_ui_thread(show)
        threading.Thread(target=work, daemon=True).start()
        return cover

    def _lib_artist_menu(self, key):
        p, act = self.p, self.act
        artist = next((x for x in self._lib_artist_data()["list"] if x["k"] == key), None)
        if artist is None:
            self._lib_go("home")
            return
        name = str(artist.get("n", strings("artist")))
        sc = self._lib_scope(("artist", key))
        msgs = [m for m in (sc["shown"] if sc else self._lib_artist_msgs(key)) if m is not None]
        qname, qsrc, qcover = (sc["name"], sc["src"], sc["cover"]) if sc else (name, ("artist", key), None)
        meta = self._lib_tracks_meta(len(msgs), self._lib_message_minutes(msgs)) if msgs else strings("no_cached_tracks")
        if sc and msgs:
            meta = f"{sc['label']} · {meta}"
        def guarded(fn):
            def run():
                if msgs:
                    fn()
                else:
                    p._bulletin(strings("no_cached_tracks_for_this_artist"), error=True)
            return run
        play_next = guarded(lambda: p._lib_play_msgs(msgs, "next", name=qname, source_key=qsrc, cover=qcover))
        add_to = guarded(lambda: p._lib_add_to_sheet(
       act, lambda cb: cb(list(msgs)), sc["label"] if sc else name, strings("n_tracks", len(msgs))))
        exclude_from_queue = guarded(lambda: p._exclude_from_queue(msgs, sc["label"] if sc else name))
        def select_tracks():
            if self.lib_state != ("artist", key):
                self._lib_go("artist", key)
            self._lib_select_all_menu()
        pinned = key in self._lib_pinned_artists()
        extras = [(strings("unpin_artist") if pinned else strings("pin_artist"),
       strings("remove_from_the_top_of_artists") if pinned else strings("always_show_at_the_top_of"),
       False, lambda: self._lib_toggle_pin_artist(key, name))]
        if msgs:
            extras += [
          p._share_playlist_opt((sc["label"] if sc and sc.get("label") else name), lambda cb: cb(list(msgs))),
          (strings("set_as_profile_playlist"), strings("use_this_artists_tracks_as_your"), False,
          lambda: p._profile_playlist_sheet(
          act, name, lambda cb: cb(list(msgs)), len(msgs)))]
        lead = None
        with tolerated():
            lead = self._artist_avatar(key, self.dp(48), name, views={})
        p._collection_sheet(
       act, name, meta, play_next, add_to,
       play=guarded(lambda: p._lib_play_msgs(msgs, "play", name=qname, source_key=qsrc, cover=qcover)),
       select=select_tracks if msgs else None,
       select_disabled=not self._lib_on_artist_page(key),
       exclude=exclude_from_queue if msgs else None,
       extras=extras,
       danger=[(strings("remove_from_library"),
       strings("change_this_later_in_the_excluded"),
       True, lambda: self._lib_exclude_artist(key, name))],
       artist_search=name,
       lead=lead)

    def _lib_chat_info(self, c):
        cached = self.p._chat_track_cache.get((c["d"], c["t"]))
        acc = self._lib_chat_account(c, cached)
        sub = (self._lib_tracks_meta(len(cached), self._lib_message_minutes(cached))
       if cached is not None else (self._lib_cached_meta(c) or strings(self._CHAT_KIND_KEYS.get(self._lib_chat_kind(c, acc), "chat"))))
        return acc, sub

    @staticmethod
    def _lib_saved_split(c):
        """Saved Messages is stored as "Saved Messages · Name"; show the short title, keep Name as subtitle."""
        n = str(c.get("n") or "")
        if c.get("s") and " \u00b7 " in n:
            t, tail = n.split(" \u00b7 ", 1)
            return t, tail
        return n, ""

    def _lib_chat_row(self, c, first, last):
        acc, sub = self._lib_chat_info(c)
        title, tail = self._lib_saved_split(c)
        if tail:
            sub = tail + " \u00b7 " + sub if sub else tail
        self._lib_row(title, sub, (lambda k=(c["d"], c["t"]): self._lib_go("chat", k)),
       first, last, glyph=("msg_groups", "msg_discussion", "msg_channel"), avatar_did=int(c["d"]), avatar_acc=acc,
       reorder_type="chats", reorder_id=(int(c["d"]), int(c["t"])),
       type_icons=self._TYPE_ICONS.get(self._lib_chat_kind(c, acc)),
       long_cb=lambda k=(c["d"], c["t"]): self._lib_chat_menu(k))

    def _lib_chat_card(self, c, grid_row):
        acc, sub = self._lib_chat_info(c)
        title, tail = self._lib_saved_split(c)
        if tail:
            sub = tail + " \u00b7 " + sub if sub else tail
        self._lib_round_card(
       grid_row, lambda size: self._lib_avatar_tile(int(c["d"]), acc, size, True),
       title, sub, lambda k=(c["d"], c["t"]): self._lib_go("chat", k), (strings("chat") + ": "),
       two_line=bool(c.get("s")),
       reorder_type="chats", reorder_id=(int(c["d"]), int(c["t"])),
       menu_cb=lambda k=(c["d"], c["t"]): self._lib_chat_menu(k))

    def _lib_friend_info(self, friend):
        uid = int(friend.get("d", friend.get("id", 0)) or 0)
        acc = int(friend.get("a", 0) or 0)
        cached = self.p._friend_track_cache.get((acc, uid))
        tot = self._lib_friend_totals(friend, cached, uid)
        sub = (self._lib_tracks_meta(*tot) if tot is not None
               else strings("profile_playlist_tap_to_load"))
        return uid, acc, sub

    def _lib_friend_totals(self, friend, cached, uid):
        """(tracks, minutes) for the card: profile music plus the music found in groups.

        Group results live in memory only while the scan runs, so the last finished scan's totals are
        stored on the friend (gn/gm) and used until a live scan has found at least as much."""
        n = m = None
        if cached is not None:
            n, m = len(cached), int(self._lib_message_minutes(cached) or 0)
        elif friend.get("cn") is not None:
            n, m = int(friend["cn"]), int(friend.get("cm", 0) or 0)
        gn, gm = int(friend.get("gn") or 0), int(friend.get("gm") or 0)
        st = self._lib_group_state(uid)
        if st is not None:
            live = self._lib_friend_group_msgs(uid)
            if live and (st["done"] or len(live) >= gn):
                gn, gm = len(live), int(self._lib_message_minutes(live) or 0)
        if n is None and not gn and friend.get("gn") is None:
            return None
        return (n or 0) + gn, (m or 0) + gm

    def _lib_friend_row(self, friend, first, last):
        uid, acc, sub = self._lib_friend_info(friend)
        self._lib_row(friend.get("n", strings("profile")), sub, (lambda user_id=uid: self._lib_go("friend", user_id)),
       first, last, glyph=("files_music", "msg_filled_data_music", "msg_music", "msg_media"), avatar_did=uid, avatar_acc=acc,
       reorder_type="friends", reorder_id=uid,
       long_cb=lambda user_id=uid: self._lib_friend_menu(user_id),
       description=strings("friend_profile_playlist") + str(friend.get("n", strings("profile"))))

    def _lib_friend_card(self, friend, grid_row):
        uid, acc, sub = self._lib_friend_info(friend)
        self._lib_round_card(
       grid_row, lambda size: self._lib_avatar_tile(uid, acc, size, True),
       friend.get("n", strings("profile")), sub,
       lambda user_id=uid: self._lib_go("friend", user_id), (strings("friend") + ": "),
       reorder_type="friends", reorder_id=uid,
       menu_cb=lambda user_id=uid: self._lib_friend_menu(user_id))

    def _lib_album_tile(self, a, name):
        base = None
        with tolerated():
            artist_name = a.get("n", "")
            cache = a.get("al") or {}
            for m in self._lib_artist_msgs(a["k"]):
                if m is not None and cache.get(self._album_norm(self._title_of(m), artist_name)) == name:
                    base = self._album_cover_view(m, radius_dp=12, glyph_sp=18)
                    break
        if base is None:
            base = self._album_cover_view(None, radius_dp=12, glyph_sp=18)
        with tolerated():
            url = ((a.get("am") or {}).get(name) or {}).get("art")
            if url:
                return self._album_itunes_cover_view(url, radius_dp=12, glyph_sp=18, base=base)
        return base

    def _lib_search_albums(self, query):
        excluded = self._lib_excluded_artists()
        out = []
        for a in self._lib_artist_data().get("list", []):
            if str(a.get("k", "")).casefold() in excluded:
                continue
            counts = {}
            for name in (a.get("al") or {}).values():
                name = str(name or "").strip()
                if name and not name.lower().endswith("- single"):
                    counts[name] = counts.get(name, 0) + 1
            for name in (a.get("am") or {}):
                name = str(name or "").strip()
                if name and not name.lower().endswith("- single"):
                    counts.setdefault(name, 0)
            for name, n in counts.items():
                if query in name.casefold():
                    out.append({"album": name, "artist": a, "n": n})
        out.sort(key=lambda e: (-e["n"], e["album"].casefold()))
        return out[:20]

    def _lib_search_results(self):
        p = self.p
        d = p._lib_data()
        query = str(self.lib_search_query or "").strip().casefold()
        if not query:
            self._lib_home()
            return
        self._lib_set_selection_context(("search",))
        contains = lambda value: query in str(value or "").casefold()
        artists = [a for a in self._lib_artist_data().get("list", [])
       if contains(a.get("n"))]
        playlists = [pl for pl in d.get("playlists", []) if contains(pl.get("name"))]
        chats = [c for c in d.get("chats", []) if contains(c.get("n"))]
        friends = [f for f in d.get("friends", []) if contains(f.get("n"))]
        track_hits = []
        track_seen = set()
        library_chat_keys = set()
        for c in d.get("chats", []):
            with tolerated():
                library_chat_keys.add((int(c.get("d", 0)), int(c.get("t", 0))))
        def add_message_track(message):
            if message is None:
                return
            with tolerated():
                title = self._title_of(message)
                artist = self._author_of(message)
                if not (contains(title) or contains(artist)):
                    return
                key = self._lib_key(message)
                if key is not None and key in track_seen:
                    return
                if key is not None:
                    track_seen.add(key)
                track_hits.append({
             "title": title, "artist": artist, "message": message,
             "key": key, "playlist_id": None
             })
        cache = getattr(p, "_chat_track_cache", {}) or {}
        for chat_key in library_chat_keys:
            if len(track_hits) >= 30:
                break
            msgs = cache.get(chat_key, []) or []
            rows = getattr(msgs, "rows", None)
            if rows is not None:
                for n, r in enumerate(rows):
                    if contains(r.get("t")) or contains(r.get("a")):
                        add_message_track(msgs[n])
                        if len(track_hits) >= 30:
                            break
            else:
                for message in msgs:
                    add_message_track(message)
        for pl in d.get("playlists", []):
            for track in pl.get("tracks", []) or []:
                title = str(track.get("t", "") or "")
                artist = str(track.get("a", "") or "")
                if not (contains(title) or contains(artist)):
                    continue
                try:
                    key = (int(track.get("i", 0)), int(track.get("d", 0)))
                except Exception:
                    key = None
                if key is not None and key in track_seen:
                    continue
                if key is not None:
                    track_seen.add(key)
                track_hits.append({
             "title": title or "Audio", "artist": artist,
             "message": p._msg_cache.get(key) if key is not None else None,
             "key": key, "playlist_id": pl.get("id"), "track": track
             })
        track_hits = track_hits[:30]
        albums = self._lib_search_albums(query)
        total = len(artists) + len(albums) + len(playlists) + len(chats) + len(friends) + len(track_hits)
        self._lib_label(strings("search_results"), strings("n_matches", total))
        if not total:
            self._lib_empty_state(strings("no_results_for_n_try_an", self.lib_search_query.strip()), 160)
            self._lib_tg_search(query, track_seen)
            return
        if self.__dict__.get("_lib_search_exp_q") != query:
            self._lib_search_exp_q = query
            self.__dict__.setdefault("_lib_search_exp", set()).clear()
        full, extras = {}, {}
        def cap(title, lst):
            shown, extra = self._lib_capped(title, lst)
            full[title], extras[title] = len(lst), extra
            return shown
        artists = cap(strings("artists"), artists)
        albums = cap(strings("albums"), albums)
        playlists = cap(strings("playlists"), playlists)
        track_hits = cap(strings("tracks"), track_hits)
        chats = cap(strings("chats"), chats)
        friends = cap(strings("friends"), friends)
        def add_section(title, entries, count_text=None):
            if not entries:
                return
            self._lib_label(title, count_text or str(full.get(title, len(entries))), extra=extras.get(title))
            for i, entry in enumerate(entries):
                yield i, entry
        for i, artist in add_section(strings("artists"), artists):
            key = str(artist.get("k", "")).casefold()
            name = str(artist.get("n", strings("artist")))
            self._lib_row(
          name, strings("n_tracks", int(artist.get('c', 0) or 0)),
          lambda k=key: self._lib_go("artist", k), i == 0, i == len(artists) - 1,
          tile_fn=lambda cd, a=artist: self._lib_artist_photo(a, cd),
          description=(strings("artist") + ": ") + name)
        for i, entry in add_section(strings("albums"), albums):
            al, art = entry["album"], entry["artist"]
            n = entry["n"]
            def open_album(a=art, name=al):
                self.__dict__.setdefault("lib_album_sel", {})[a["k"]] = name
                self._lib_go("artist", str(a.get("k", "")).casefold())
            self._lib_row(
          al, str(art.get("n", "Artist")) + ((" · " + strings("n_tracks", n)) if n else ""),
          open_album, i == 0, i == len(albums) - 1,
          tile_fn=lambda cd, a=art, name=al: self._lib_album_tile(a, name),
          description=(strings("album") + ": ") + al)
        for i, playlist in add_section(strings("playlists"), playlists):
            tracks = playlist.get("tracks", []) or []
            self._lib_row(
          _pln(playlist.get("name", strings("playlist"))),
          self._lib_tracks_meta(len(tracks), p._lib_minutes(tracks)),
          lambda pid=playlist.get("id"): self._lib_go("pl", pid),
          i == 0, i == len(playlists) - 1,
          cover_ms=self._lib_playlist_cover_messages(tracks),
          description=(strings("playlist") + ": ") + _pln(playlist.get("name", strings("playlist"))))
        for i, entry in add_section(strings("tracks"), track_hits):
            message = entry.get("message")
            playlist_id = entry.get("playlist_id")
            track = entry.get("track")
            if message is not None:
                callback = lambda m=message: p._lib_play_msgs([m], "play")
            elif playlist_id is not None:
                callback = lambda pid=playlist_id: self._lib_go("pl", pid)
            else:
                callback = lambda: None
            if message is None and track is None:
                track = {"t": entry.get("title") or "Audio"}
            self._lib_track_row(
          message, track, callback,
          lambda m=message, t=track, pid=playlist_id: self._lib_track_menu(m, t, pid, selectable=False),
          i == 0, i == len(track_hits) - 1, selectable=False)
        for i, chat in add_section(strings("chats"), chats):
            self._lib_chat_row(chat, i == 0, i == len(chats) - 1)
        for i, friend in add_section(strings("friends"), friends):
            self._lib_friend_row(friend, i == 0, i == len(friends) - 1)
        if full.get(strings("tracks"), 0) >= 30:
            self._lib_hint(strings("showing_the_first_30_track_matches"))
        self._lib_tg_search(query, track_seen)

    def _lib_home(self):
        p = self.p
        d = p._lib_data()
        def playlists():
            with tolerated():
                p._smart_sync()
            p._lib_liked_playlist(True)
            p._dl_pl(True)
            p._pp_pl(True)
            pls = d.get("playlists", [])
            self._lib_section(
          "playlists", strings("playlists"), pls,
          lambda pl, first, last: self._lib_playlist_entry_row(pl, first, last),
          lambda pl, row: self._lib_playlist_entry_card(pl, row),
          sort=self._lib_playlist_list_sort_menu, sort_desc=strings("sort_playlists"))
            self._lib_prefetch_covers(pls)
            if not pls:
                self._lib_empty_state(strings("no_playlists_yet_use_add_to"), 128)
        def chats():
            entries = d.get("chats", [])
            self._lib_section("chats", strings("chats"), entries, self._lib_chat_row, self._lib_chat_card,
                              sort=self._lib_chat_sort_menu, sort_desc=strings("sort_chats"))
            self._lib_row(strings("chats_pick_row"), strings("chats_pick_row_sub"), self._lib_chats_pick, True, True,
                          tile_fn=lambda cd: self._lib_tile_b(None, cd, None, None, ("msg_add", "msg_contact_add", "msg_groups")),
                          description=strings("chats_pick_row"), top_margin_dp=8)
            if not entries:
                self._lib_empty_state(strings("add_a_chat_from_its_music"), 128)
        def friends():
            entries = d.get("friends", [])
            self._lib_section("friends", strings("friends"), entries, self._lib_friend_row, self._lib_friend_card)
            if not entries:
                self._lib_empty_state(strings("add_a_user_from_their_music"), 128)
        section_builders = {
       "playlists": playlists,
       "chats": chats,
       "friends": friends,
       "artists": self._lib_artists_section,
       "local": self._lib_local_section,
       "recent": self._lib_recent_section,
       "stats": self._lib_stats_section,
       }
        order = list(p._library_section_order())
        if self.__dict__.get("_lib_shown", False) or len(order) < 2:
            for section in order:
                section_builders[section]()
            return
        tok = self.__dict__.get("_lib_rtok")
        box = self.lib_box
        def step(i):
            if tok != self.__dict__.get("_lib_rtok"):
                return
            n0 = int(box.getChildCount())
            try:
                section_builders[order[i]]()
            except Exception:
                self._lib_hint(strings("library_couldnt_load"))
            with tolerated():
                if self._lib_tab():
                    n1 = int(box.getChildCount())
                    for k in range(n0, min(n1, n0 + 14)):
                        v = box.getChildAt(k)
                        v.setAlpha(0.0)
                        v.setTranslationY(float(self.dp(10)))
                        v.animate().alpha(1.0).translationY(0.0).setDuration(220).setStartDelay(
                      min(k - n0, 6) * 20).start()
            if i + 1 < len(order):
                self.handler.post(self.Run(lambda: step(i + 1)))
            elif not self.__dict__.get("_lib_pre"):
                self.handler.postDelayed(self.Run(self._lib_load_covers), 30)
        self.handler.post(self.Run(lambda: step(0)))

    def _lib_remove_track(self, pid, t):
        pl = self.p._lib_pl(pid)
        gh = self.__dict__.get("_pl_ghosts", {}).get(pid)
        if gh:
            gh[:] = [g for g in gh if g[1] is not t]
        if pl is not None and t in pl["tracks"]:
            pl["tracks"].remove(t)
            self.p._lib_save()
        self._lib_render()

    def _lib_track_menu(self, m, t=None, pid=None, selectable=True, stats_remove=False):
        p, act = self.p, self.act
        track_key = self._lib_key(m, t)
        if m is None:
            st = "gone"
            with tolerated():
                st = p._resolver.state(self._lib_key(track=t))
            if st == "loading":
                p._bulletin(strings("still_loading_this_song"))
                return
            if st == "failed":
                p._resolver.retry([self._lib_key(track=t)])
                self._lib_render()
                return
            p._unavail_track_dialog(t, None, pid, after=self._lib_render)
            return
        hero = [(strings("play_next"), lambda: p._lib_play_msgs([m], "next", keep_order=False), False),
       p._hero_add_to(act, m)]
        if selectable:
            hero.append((strings("select"), lambda: self._lib_begin_selection(track_key), False))
        if pid:
            hero.append((strings("remove"), lambda: self._lib_remove_track(pid, t), True))
        if stats_remove and t is not None:
            hero.append((strings("remove_from_stats"), lambda: self._lib_stats_remove(t), True))
        p._track_sheet(act, m, hero, editor=self)

    def _lib_undo_tracks(self, pid, snap, text, done_text):
        def restore():
            pl = self.p._lib_pl(pid)
            if pl is None:
                return False
            pl["tracks"][:] = snap[0]
            if snap[1] is None:
                pl.pop("sm", None)
            else:
                pl["sm"] = snap[1]
            self.p._lib_save()
            with tolerated():
                self._lib_render()
            return True
        self._start_undo(snap, text, restore, done_text)

    def _lib_reverse_playlist(self, pid):
        pl = self.p._lib_pl(pid)
        if pl is None:
            return
        snap = (list(pl["tracks"]), pl.get("sm"))
        pl["tracks"].reverse()
        self.p._lib_save()
        self._lib_render()
        self._lib_undo_tracks(pid, snap, strings("playlist_reversed"), strings("reverse_undone"))

    def _lib_sort_playlist(self, pid, mode):
        pl = self.p._lib_pl(pid)
        if pl is None:
            return
        tracks = pl["tracks"]
        snap = (list(tracks), pl.get("sm"))
        descending = mode.endswith("_desc")
        base = mode[:-5] if descending else mode
        if base == "title":
            tracks.sort(key=lambda t: (str(t.get("t", "")).lower(), str(t.get("a", "")).lower()), reverse=descending)
        elif base == "artist":
            tracks.sort(key=lambda t: (str(t.get("a", "")).lower(), str(t.get("t", "")).lower()), reverse=descending)
        elif base == "duration":
            tracks.sort(key=lambda t: int(t.get("s", 0)), reverse=descending)
        elif base == "shuffle":
            random.shuffle(tracks)
        else:
            self._lib_reverse_playlist(pid)
            return
        pl["sm"] = [base, bool(descending)]
        self.p._lib_save()
        self._lib_render()
        if base == "shuffle":
            self._lib_undo_tracks(pid, snap, strings("playlist_shuffled"), strings("shuffle_undone"))
        else:
            self._lib_undo_tracks(pid, snap, strings("list_sorted"), strings("sort_undone"))

    def _lib_playlist_sort_menu(self, pid):
        pl = self.p._lib_pl(pid)
        if pl is None:
            return
        self._lib_sort_sheet(
       strings("sort_playlist"), pl["name"],
       [("title", strings("title"), strings("track_title")),
       ("artist", strings("artist"), strings("artist_name")),
       ("duration", strings("duration"), strings("track_length")),
       ("shuffle", strings("shuffle"), strings("random_order"))],
       lambda mode, desc: self._lib_sort_playlist(pid, mode + ("_desc" if desc else "")),
       desc=bool((pl.get("sm") or [None, False])[1]),
       current=lambda: (pl.get("sm") or [None])[0],
       extra=[(strings("reverse_order"), strings("reverse_the_current_track_order"), False,
       lambda: self._lib_reverse_playlist(pid))])

    def _lib_playlist_menu(self, pid):
        p, act = self.p, self.act
        pl = p._lib_pl(pid)
        if pl is None:
            self._lib_go("home")
            return
        tracks = pl["tracks"]
        name = pl["name"]
        meta = self._lib_tracks_meta(len(tracks), p._lib_minutes(tracks))
        def rename():
            def save(text):
                if text:
                    p._lib_rename(pid, text)
                self.lib_confirm = None
                self._lib_render()
            self._prompt_text(strings("rename_playlist"), name, strings("playlist_name"), save)
        def delete():
            d = p._lib_data()
            snap = (list(d["playlists"]), d.get("last"))
            p._lib_delete(pid)
            self._lib_go("home")
            self._lib_undo_list("playlists", snap, strings("deleted_n", name))
        p._collection_sheet(
       act, name, meta,
       lambda: p._lib_play(act, tracks, "next", name=name),
       lambda: p._lib_add_to_sheet(
       act, (lambda cb: cb(tracks)), name, strings("n_tracks", len(tracks)), exclude=pid),
       play=lambda: p._lib_play(act, tracks, "play", name=name, source_key=("playlist", pid)),
       select=lambda: self._lib_select_all_menu(),
       select_disabled=not self._lib_on_page("pl", pid),
       exclude=lambda: p._exclude_from_queue(self._lib_known(tracks), name),
       extras=[
       (strings("sort_tracks"), strings("sort_by_title_artist_duration_or"), False,
       lambda: self._lib_playlist_sort_menu(pid))] + ([] if p._lib_protected(pl) else [
       (strings("rename_playlist"), strings("change_the_playlist_name"), False, rename)]) + [
       p._share_playlist_opt(name, lambda cb: cb(tracks))] + ([] if pid == "profile" else [
       (strings("set_as_profile_playlist"), strings("use_this_playlist_as_your_profile"), False,
       lambda: p._profile_playlist_sheet(
       act, name, lambda cb: p._lib_resolve(act, tracks, cb), len(tracks)))]),
       danger=[] if p._lib_protected(pl) else [(strings("delete_playlist"), "", True, delete)],
       playlist=pl)

    def _dl_autoclean(self, pl):
        """Downloaded Songs only lists what is on disk: drop tracks whose file is gone (folder still there)
        or whose message is known and not downloaded, with no prompt."""
        p = self.p
        tracks = pl["tracks"]
        msgs = self._lib_known(tracks)
        rs = p._resolver
        stale = []
        for t, m in zip(tracks, msgs):
            lf = str(t.get("lf") or "")
            if lf:
                f = jclass("java.io.File")(lf)
                par = f.getParentFile()
                if (not bool(f.exists())) and par is not None and bool(par.exists()):
                    stale.append(t)
            elif m is not None:
                if not p._is_downloaded(m) and not p._is_loading(m):
                    stale.append(t)
            elif rs.state((int(t["i"]), int(t["d"]))) == "gone":
                stale.append(t)
        if stale:
            ids = {id(t) for t in stale}
            pl["tracks"] = [t for t in tracks if id(t) not in ids]
            p._lib_save()
            p._bulletin(strings("removed_n_not_downloaded", len(stale)))

    def _lib_playlist_view(self, pid):
        p = self.p
        pl = p._lib_pl(pid)
        if pl is None:
            self._lib_go("home")
            return
        p._lib_data()["last"] = pid
        self._lib_set_selection_context(("pl", pid))
        tracks = pl["tracks"]
        name = pl["name"]
        act = self.act
        dl = pid == "downloaded"
        rs = p._resolver
        def tkey(t):
            return (int(t["i"]), int(t["d"]))
        if dl:
            with tolerated():
                self._dl_autoclean(pl)
            tracks = pl["tracks"]
        ghosts = self.__dict__.setdefault("_pl_ghosts", {}).setdefault(pid, [])
        if ghosts:
            tracks = list(tracks)
            for gi, gt in sorted(ghosts, key=lambda g: g[0]):
                tracks.insert(min(gi, len(tracks)), gt)
        msgs = self._lib_known(tracks)
        rs.request_tracks([t for t, m in zip(tracks, msgs) if m is None])
        if any(m is None for m in msgs):
            msgs = self._lib_known(tracks)
        def droppable(t):
            lf = str(t.get("lf") or "") if dl else ""
            if not lf:
                return True
            with tolerated():
                f = jclass("java.io.File")(lf)
                par = f.getParentFile()
                return (not bool(f.exists())) and par is not None and bool(par.exists())
            return False
        if pid != "profile" and not dl:
            pend = [t for t, m in zip(tracks, msgs)
                    if m is None and rs.state(tkey(t)) == "gone" and droppable(t)]
            self.__dict__.setdefault("_pl_pending", {})[pid] = pend
        loading_n = sum(1 for t, m in zip(tracks, msgs) if m is None and rs.state(tkey(t)) == "loading")
        failed_n = sum(1 for t, m in zip(tracks, msgs) if m is None and rs.state(tkey(t)) == "failed")
        meta = self._lib_tracks_meta(len(tracks), p._lib_minutes(tracks))
        if loading_n:
            meta += strings("loading_n", loading_n)
        elif failed_n:
            meta += strings("n_couldnt_load", failed_n)
        self._lib_detail_header(name, meta,
       lambda: self._lib_go("home"),
       lambda: self._lib_playlist_menu(pid),
       sync_pid=pid if pid in ("profile", "downloaded") else None)
        self._lib_detail_actions(
       lambda: p._lib_play(act, tracks, "play", name=name, source_key=("playlist", pid)),
       lambda: p._lib_play(act, tracks, "play", shuffle=True, name=name, source_key=("playlist", pid)),
       )
        if dl:
            fixed = False
            for t, m in zip(tracks, msgs):
                if m is not None and t.get("stub"):
                    t.update(p._lib_track(m))
                    t.pop("stub", None)
                    fixed = True
            if fixed:
                p._lib_save()
        if not tracks:
            self._lib_empty_state((strings("searching_for_downloaded_songs") if p.__dict__.get("_dl_busy") or p.__dict__.get("_dl_deep_busy")
          else "No downloaded songs yet. Tap the sync button to search.") if dl else
          strings("this_playlist_is_empty_use_add"))
        def dl_tail():
            deep = bool(p.__dict__.get("_dl_deeped"))
            def dig():
                def done(n):
                    p._dl_deeped = True
                    p._bulletin(strings("couldnt_read_telegrams_storage_index") if n < 0 else
                strings("added_n_downloaded_tracks", n) if n else
                strings("no_new_downloaded_tracks_found"), error=n < 0)
                    if self.lib_state == ("pl", pid):
                        self._lib_render()
                p._bulletin(strings("searching_for_downloaded_songs"))
                p._dl_scan(lambda: p._dl_deep(done))
                if self.lib_state == ("pl", pid):
                    self._lib_render()
            busy = bool(p.__dict__.get("_dl_busy") or p.__dict__.get("_dl_deep_busy"))
            self._lib_tail_row(strings("searching_for_downloaded_songs") if busy else
                               strings("search_again") if deep else strings("find_downloaded_songs"),
                               dig, busy=busy)
        def profile_note():
            self._lib_hint(strings("profile_playlist_note"))
        tail = dl_tail if dl else profile_note if pid == "profile" else None
        def retry_failed():
            rs.retry([tkey(t) for t, m in zip(tracks, msgs)
          if m is None and rs.state(tkey(t)) == "failed"])
            self._lib_render()
        def row_at(i):
            t, m = tracks[i], msgs[i]
            if m is None:
                st = rs.state(tkey(t))
                if st == "loading":
                    on_click = lambda: p._bulletin(strings("still_loading_this_song"))
                elif st == "failed":
                    on_click = retry_failed
                else:
                    on_click = lambda tt=t: self._lib_track_menu(None, tt, pid)
            else:
                on_click = lambda tt=t: p._lib_play(
             act, tracks, "play", start=(tt["i"], tt["d"]), name=name, source_key=("playlist", pid))
            on_more = lambda mm=m, tt=t: self._lib_track_menu(mm, tt, pid)
            return m, t, on_click, on_more
        self._lib_render_track_rows(len(tracks), row_at, playlist_id=pid, tail=tail)
        if tail is not None and not tracks:
            tail()

    def _lib_fetch_chat_tracks(self, key, act, callback=None, since_id=0, force=False, on_batch=None):
        p = self.p
        key = tuple(key)
        cached = p._chat_track_cache.get(key)
        if cached is not None and not force:
            if callback is not None:
                callback(cached)
            return
        if callback is not None:
            self.lib_waiters.setdefault(key, []).append(callback)
        bb = self.__dict__.setdefault("_lib_bb", {})
        if on_batch is not None:
            cbs, buf = bb.setdefault(key, ([], []))
            cbs.append(on_batch)
            for b in list(buf):
                with tolerated():
                    on_batch(*b)
        if key in self.lib_loading:
            return
        chat = p._lib_chat_entry(key)
        if chat is None:
            for fn in self.lib_waiters.pop(key, []):
                fn([])
            return
        self.lib_loading.add(key)
        def publish_ready(used):
            self.lib_loading.discard(key)
            bb.pop(key, None)
            done_stream = self.lib_streams.get(key)
            if done_stream is not None:
                self._lib_follow_merge(done_stream, True)
            p._chat_track_cache[key] = used
            self.__dict__.setdefault("_lib_topic_groups", {}).pop(key, None)
            self.lib_streams.pop(key, None)
            p._activity_status(("chat_stream", key), None)
            p.__dict__.setdefault("_lib_fresh", {})[("c",) + key] = time.time()
            if used and not self.__dict__.get("_artist_scanning"):
                p._artist_dirty = True
                self._lib_artist_auto()
            if used:
                if len(used) >= 128:
                    self._lib_store_counts_async(chat, used, ("chat", key))
                else:
                    self._lib_store_counts(chat, used)
            p._request_library_refresh()
            for fn in self.lib_waiters.pop(key, []):
                with tolerated():
                    fn(used)
            if self._lib_on_chat(key):
                self._lib_render()
        def ready(used):
            if not since_id:
                publish_ready(used)
                return
            def merge_incremental():
                merged = None
                with tolerated():
                    old = p._chat_track_cache.revive(key)
                    if old is not None and getattr(old, "rows", None) is not None:
                        if used:
                            try:
                                acc = int(old._idx.acc)
                            except Exception:
                                acc = int(used[0].currentAccount)
                            nidx = p._tstore.append(key, used, acc)
                            if nidx is not None:
                                merged = _LazyTracks(p._chat_track_cache, key, idx=nidx)
                        else:
                            merged = old
                    elif old is not None and getattr(old, "_objs", None) is not None:
                        combined = list(used or []) + list(old._objs or [])
                        by_key = {}
                        for item in combined:
                            with tolerated():
                                by_key[(int(item.getId()), int(item.getDialogId()))] = item
                        merged = sorted(by_key.values(), key=lambda m: -int(m.getId()))
                if merged is None:
                    try:
                        run_on_ui_thread(failed)
                    except Exception:
                        failed()
                    return
                def commit():
                    publish_ready(merged)
                try:
                    run_on_ui_thread(commit)
                except Exception:
                    commit()
            threading.Thread(target=merge_incremental, daemon=True,
          name="smq-incremental-chat-merge").start()
        def failed():
            self.lib_loading.discard(key)
            bb.pop(key, None)
            self.lib_streams.pop(key, None)
            p._activity_status(("chat_stream", key), None)
            stale = None
            with tolerated():
                stale = p._chat_track_cache.revive(key)
            if stale is None:
                self.__dict__.setdefault("_lib_failed", set()).add(key)
            for fn in self.lib_waiters.pop(key, []):
                with tolerated():
                    fn(stale if stale is not None else [])
            if self._lib_on_chat(key):
                self._lib_render()
        def batches(batch, count, total):
            cbs, buf = bb.setdefault(key, ([], []))
            buf.append((batch, count, total))
            for cb in list(cbs):
                with tolerated():
                    cb(batch, count, total)
        def launch(acc):
            self.handler.post(self.Run(lambda: p._fetch_scope_tracks(
           None, chat["d"], chat["t"], [], ready, act, on_fail=failed,
           since_id=since_id, on_batch=batches, silent=True, acc=acc)))
        def unreachable(msg):
            p._bulletin(msg, error=True)
            failed()
        acc0 = self._lib_live_acc(chat)
        if acc0 is None and int(chat["d"]) < 0:
            self._lib_wait_account(chat, launch, unreachable)
        else:
            launch(acc0)

    def _lib_wait_account(self, chat, go, fail, waited=0):
        """The chat's account is logged out. Wait briefly for the @username re-link to find another
        account; without a saved username (or on timeout) report it instead of loading forever."""
        p = self.p
        a = int(chat.get("a", 0) or 0)
        if p._acc_live(a):
            go(a)
            return
        name = str(chat.get("n") or "")
        if not str(chat.get("u") or "").strip():
            fail(strings("chat_unreachable_no_username", name))
            return
        if waited >= 20000:
            fail(strings("chat_unreachable_timeout", name))
            return
        self.handler.postDelayed(self.Run(lambda: self._lib_wait_account(chat, go, fail, waited + 1000)), 1000)

    def _lib_stream_begin(self, key, base=None, mode="initial", known_ids=None):
        key = tuple(key)
        tail = []
        known = set(known_ids or ())
        if known_ids is None:
            rows = getattr(base, "rows", None) if base is not None else None
            if rows is not None:
                try:
                    known = set(int(r.get("i", 0) or 0) for r in rows)
                except Exception:
                    known = set()
            elif base is not None and mode != "rescan":
                objs = getattr(base, "_objs", None)
                if objs is not None:
                    try:
                        known = set(int(m.getId()) for m in objs if m is not None)
                    except Exception:
                        known = set()
        display = _ProgressiveChatTracks(base if base is not None else [], tail)
        stream = {"base": base if base is not None else [], "tail": tail,
       "display": display, "known": known, "mode": mode, "count": 0}
        self.lib_streams[key] = stream
        return stream

    def _lib_follow_stream(self, key, src):
        st = self.lib_streams.get(tuple(key))
        if st is not None:
            st["follow"] = {"src": src, "idx": len(st["tail"]), "state": {"keys": None, "desc": None}}

    def _lib_follow_merge(self, stream, final=False):
        fol = stream.get("follow")
        if fol is None:
            return
        p = self.p
        if getattr(p, "_queue_scope_key", None) != fol["src"]:
            stream["follow"] = None
            return
        if p.__dict__.get("_queue_build_state") is not None:
            return
        items = stream["tail"][fol["idx"]:]
        fol["idx"] = len(stream["tail"])
        with tolerated():
            p._queue_insert_sorted(items, fol["state"], final)

    def _lib_stream_meta_text(self, stream):
        n = len(stream["display"])
        if stream["mode"] == "rescan":
            return strings("n_tracks_rescanning", n)
        if n <= 0:
            return strings("loading_tracks")
        total = int(stream.get("total", 0) or 0)
        if total >= n:
            return strings("n_of_n_tracks_loaded", n, total)
        return strings("n_tracks_loaded", n)

    def _lib_stream_batch(self, key, batch, count=0, total=0):
        key = tuple(key)
        stream = self.lib_streams.get(key)
        if stream is None:
            return
        added = 0
        for m in batch or []:
            try:
                mid = int(m.getId())
            except Exception:
                continue
            if mid in stream["known"]:
                continue
            stream["known"].add(mid)
            stream["tail"].append(m)
            k = self.p._msg_key(m)
            if k:
                self.p._msg_cache[k] = m
            added += 1
        if added:
            self._lib_follow_merge(stream)
        stream["count"] = int(count or stream["count"])
        with tolerated():
            stream["total"] = max(int(stream.get("total", 0) or 0), int(total or 0))
        with tolerated():
            if stream["total"] and self._lib_on_chat(key):
                self._sync_pct_set(min(99, int(100 * int(stream["count"]) / int(stream["total"]))))
        if self.__dict__.get("_lib_replay"):
            return
        viewing = self._lib_tab() and self._lib_on_chat(key)
        if viewing:
            self.p._activity_status(("chat_stream", key), None)
        else:
            visible_n = len(stream["tail"])
            self.p._activity_status(("chat_stream", key),
          (strings("rescanning_chat_n_new_tracks_found", visible_n) if stream["mode"] == "rescan"
          else strings("loading_chat_n_tracks_loaded", visible_n)))
        if not added or not viewing:
            return
        loader = self.lib_track_loader
        if loader is not None and loader.get("context") == self.lib_state:
            loader["count"] = len(stream["display"])
            self._lib_sync_last_corners()
            self.handler.postDelayed(self.Run(self._lib_maybe_load_more), 30)
            with tolerated():
                meta = self._lib_stream_meta_text(stream)
                self.lib_detail_base_meta = meta
                if self.lib_detail_meta is not None and not self.lib_sel_mode:
                    self.lib_detail_meta.setText(meta)
        else:
            self._lib_render()

    def _lib_chat_rescan(self, key, full=False):
        p, act = self.p, self.act
        key = tuple(key)
        self.__dict__.setdefault("_lib_failed", set()).discard(key)
        p.__dict__.setdefault("_lib_empty", set()).discard(key)
        old = p._chat_track_cache.get(key)
        before = len(old) if old is not None else 0
        prep_key = ("chat_rescan_prep", key)
        p._activity_status(prep_key, strings("preparing_chat_rescan"))
        p._bulletin(strings("checking_for_new_music") if not full and old is not None else strings("rescanning"))
        def prepare():
            since = 0
            known_ids = set()
            try:
                rows = getattr(old, "rows", None) if old is not None else None
                if rows is not None:
                    known_ids = set(int(r.get("i", 0) or 0) for r in rows)
                    if not full and p._tstore.enabled() and known_ids:
                        since = max(known_ids)
                else:
                    objs = getattr(old, "_objs", None) if old is not None else None
                    if objs is not None:
                        known_ids = set()
                        top = 0
                        for message in objs:
                            with tolerated():
                                mid = int(message.getId())
                                known_ids.add(mid)
                                top = max(top, mid)
                        if not full and p._tstore.enabled():
                            since = top
            except Exception:
                since = 0
            def start_fetch():
                p._activity_status(prep_key, None)
                self._lib_stream_begin(
            key, base=old if old is not None else [], mode="rescan",
            known_ids=known_ids)
                if self._lib_tab() and self._lib_on_chat(key):
                    self._lib_render()
                def finished(found):
                    with tolerated():
                        n = len(found) if found is not None else 0
                        if not since:
                            p._bulletin(strings("n_tracks_loaded_2", n))
                        elif n > before:
                            d = n - before
                            p._bulletin(strings("n_new_tracks_found", d))
                        else:
                            p._bulletin(strings("no_new_music"))
                self._lib_fetch_chat_tracks(
            key, act, finished, since_id=since, force=True,
            on_batch=lambda batch, count, total: self._lib_stream_batch(
            key, batch, count, total))
            try:
                run_on_ui_thread(start_fetch)
            except Exception:
                start_fetch()
        threading.Thread(target=prepare, daemon=True, name="smq-chat-rescan-plan").start()

    def _lib_chat_menu(self, key):
        p, act = self.p, self.act
        key = tuple(key)
        chat = next((c for c in p._lib_data()["chats"] if (c["d"], c["t"]) == key), None)
        if chat is None:
            self._lib_go("home")
            return
        msgs = p._chat_track_cache.get(key)
        if msgs is None:
            meta = strings("loading_tracks")
        else:
            cached_meta = self._lib_cached_meta(chat)
            if cached_meta is not None:
                meta = cached_meta
            elif len(msgs) >= 128:
                meta = self._lib_tracks_meta(len(msgs), 0)
            else:
                meta = self._lib_tracks_meta(len(msgs), self._lib_message_minutes(msgs))
        sc = self._lib_scope(("chat", key))
        def scoped():
            return [m for m in sc["shown"] if m is not None]
        if sc:
            items = scoped()
            meta = f"{sc['label']} · " + self._lib_tracks_meta(len(items), self._lib_message_minutes(items))
        def play_next():
            if sc:
                p._lib_play_msgs(scoped(), "next", name=sc["name"], source_key=sc["src"])
                return
            self._lib_fetch_chat_tracks(key, act, lambda found: p._lib_play_msgs(
          found, "next", name=chat["n"]))
        def play_all():
            if sc:
                p._lib_play_msgs(scoped(), "play", name=sc["name"], source_key=sc["src"])
                return
            self._lib_fetch_chat_tracks(key, act, lambda found: p._lib_play_msgs(
          found, "play", name=chat["n"]))
        def add_to():
            if sc:
                p._lib_add_to_sheet(act, lambda cb: cb(scoped()), sc["label"], sc["label"])
                return
            self._lib_add_chat_items_to_sheet(key, chat, act)
        def rescan(full=False):
            self._lib_chat_rescan(key, full)
        def remove():
            d = p._lib_data()
            snap = (list(d["chats"]), None)
            p._lib_remove_chat(chat["d"], chat["t"])
            self._lib_go("home")
            self._lib_undo_list("chats", snap, strings("removed_n", chat['n']))
        lead = None
        with tolerated():
            lead = self._lib_avatar_tile(int(chat["d"]), self._lib_chat_info(chat)[0], self.dp(48), True)
        p._collection_sheet(
       act, chat["n"], meta, play_next, add_to,
       play=play_all,
       select=lambda: self._lib_select_all_menu(),
       select_disabled=not self._lib_on_page("chat", key),
       exclude=lambda: p._exclude_from_queue(scoped() if sc else msgs, sc["label"] if sc else chat["n"]),
       extras=[
       (strings("rescan_this_chat"), strings("checks_for_new_songs_hold_for"), False, rescan, "", None,
       lambda: rescan(True)),
       p._share_playlist_opt(
       sc["label"] if sc else chat["n"],
       (lambda cb: cb(scoped())) if sc else (lambda cb: self._lib_fetch_chat_tracks(key, act, cb))),
       (strings("set_as_profile_playlist"), strings("use_this_chats_music_as_your"), False,
       lambda: p._profile_playlist_sheet(
       act, sc["label"] if sc else chat["n"],
       (lambda cb: cb(scoped())) if sc else (lambda cb: self._lib_fetch_chat_tracks(key, act, cb)),
       len(scoped()) if sc else len(msgs) if msgs is not None else None))],
       danger=[(strings("remove_from_library"), strings("this_only_removes_the_saved_shortcut"), True, remove)],
       header_action=(("msg_viewintopic", "msg_openin", "msg_profile"),
       strings("open_chat"), lambda: p._open_chat_scope(chat["d"], sc["topic"] if sc else chat["t"])),
       lead=lead)

    def _lib_add_chat_items_to_sheet(self, key, chat, act):
        self.p._lib_add_to_sheet(
       act,
       (lambda cb: self._lib_fetch_chat_tracks(key, act, cb)),
       chat["n"], chat["n"],
       )

    def _lib_live_acc(self, chat):
        a = int(chat.get("a", 0) or 0)
        p = self.p
        if p._acc_live(a):
            return a
        if int(chat.get("d", 0) or 0) > 0:
            with tolerated():
                return int(find_class("org.telegram.messenger.UserConfig").selectedAccount)
        with tolerated():
            p._lib_rebind(chat)
            a = int(chat.get("a", 0) or 0)
        return a if p._acc_live(a) else None

    def _lib_on_chat(self, key):
        if key is None:
            return False
        key = tuple(key)
        st = self.lib_state
        if st == ("chat", key):
            return True
        return bool(key[1] == 0 and st == ("friend", key[0])
                    and self._lib_friend_tab(key[0]) in ("shared", "all"))

    _FRIEND_TABS = ("all", "profile", "shared", "groups")

    def _lib_friend_tab(self, uid):
        """A friend's page always opens on All; a tab you pick only lasts for this visit."""
        t = self.__dict__.setdefault("_ftab_now", {}).get(int(uid))
        return t if t in self._FRIEND_TABS else "all"

    def _lib_friend_tabs(self, uid):
        cur = self._lib_friend_tab(uid)
        chips = [{"title": strings("all"), "lead": None},
                 {"title": strings("tab_profile_music"), "lead": None},
                 {"title": strings("tab_shared_music"), "lead": None},
                 {"title": strings("tab_group_music"), "lead": None}]
        def pick(i):
            self.__dict__.setdefault("_ftab_now", {})[int(uid)] = self._FRIEND_TABS[i]
            self._lib_render()
        self._chip_row(("ftab", uid), chips, self._FRIEND_TABS.index(cur), pick, fill=True)

    def _lib_msg_added(self, m):
        synth = self.p.__dict__.get("_pm_synth_keys", ())
        try:
            if (int(m.getId()), int(m.getDialogId())) in synth:
                return int(m.getDocument().date)
        except Exception:
            pass
        try:
            return int(m.messageOwner.date)
        except Exception:
            return 0

    def _lib_friend_all_merge(self, profile, shared, groups=()):
        cache = self.__dict__.setdefault("_lib_all_cache", {})
        sig = (id(profile), len(profile), id(shared), len(shared), len(groups), id(groups[0]) if groups else 0)
        hit = cache.get(sig[:1] + sig[2:3])
        if hit is not None and hit[0] == sig:
            return hit[1]
        items = []
        for i, m in enumerate(profile):
            if m is not None:
                items.append((self._lib_msg_added(m), 0, i, m))
        for i in range(min(len(shared), 2000)):
            with tolerated():
                m = shared[i]
                if m is not None:
                    items.append((self._lib_msg_added(m), 1, i, m))
        for i, m in enumerate(groups):
            if m is not None:
                items.append((self._lib_msg_added(m), 2, i, m))
        items.sort(key=lambda t: (-t[0], t[1], t[2]))
        seen, out = set(), []
        for _d, _s, _i, m in items:
            did = None
            with tolerated():
                did = int(m.getDocument().id)
            if did is not None:
                if did in seen:
                    continue
                seen.add(did)
            out.append(m)
        cache[sig[:1] + sig[2:3]] = (sig, out)
        return out

    def _lib_group_state(self, uid):
        return self.p.__dict__.setdefault("_fgrp", {}).get(int(uid))

    def _lib_friend_group_start(self, uid, force=False):
        """Looks for this user's music in the library's groups in the background (3 groups at a time)."""
        from ..telegram_io import _FromUserFetcher
        p, uid = self.p, int(uid)
        states = p.__dict__.setdefault("_fgrp", {})
        old = states.get(uid)
        if old is not None and (old["active"] or old["todo"] or old["scan"] or (old["done"] and not force)):
            return old  # still running (or finished): a re-render must never restart it
        todo, seen = [], set()
        for c in p._lib_data()["chats"]:
            d = int(c["d"])
            if d < 0 and d not in seen:  # channels never match: their posts have no individual sender
                seen.add(d)
                a = None
                with tolerated():
                    a = self._lib_live_acc(c)
                if a is not None:
                    todo.append((d, int(a)))
        st = {"msgs": {}, "todo": todo, "total": len(todo), "n": 0, "active": 0, "done": False, "sig": None,
              "out": [], "errors": {}, "scan": False, "rt": 0.0}
        states[uid] = st
        pkey = ("fgrp", uid)

        def redraw():
            st["tm"] = False
            if self.lib_state != ("friend", uid):
                return
            count = len(self._lib_friend_group_msgs(uid))
            if count != st.get("shown"):
                st["shown"], st["rt"] = count, time.time()
                self._lib_render()

        def changed(found):
            """A rebuild costs most of a second on a big page: at most one every 3s, and only for new tracks."""
            if not found or self.lib_state != ("friend", uid) or st.get("tm"):
                return
            st["tm"] = True
            wait = max(0.1, 3.0 - (time.time() - st["rt"]))
            self.handler.postDelayed(self.Run(redraw), int(wait * 1000))

        def pump():
            while st["active"] < 3 and st["todo"]:
                did, acc = st["todo"].pop(0)
                st["active"] += 1
                if did in p.__dict__.setdefault("_fgrp_nofilter", set()):  # the server refused this search before
                    finished(did, None, "INPUT_FILTER_INVALID")
                    continue
                try:
                    _FromUserFetcher(p, acc, did, uid, lambda tr, err, cn, d=did: finished(d, tr, err),
                                     cap=1000).start()
                except Exception as e:
                    finished(did, None, str(e))
            if not st["todo"] and not st["active"] and not st["scan"] and not st["done"]:
                st["done"] = True
                with tolerated():
                    p._prog_end(pkey)
                with tolerated():
                    self._lib_friend_group_save(uid, st)
                if self.lib_state == ("friend", uid) or self.lib_state == ("home", None):
                    self._lib_render()

        def finished(did, tracks, err=None):
            st["active"] -= 1
            st["n"] += 1
            tracks = list(tracks or [])
            st.get("pending", set()).discard(did)
            if err and not tracks:  # the sender search was refused: fall back to the chat if it is already loaded
                st["errors"][did] = str(err)
                if "INPUT_FILTER_INVALID" in str(err).upper():
                    p.__dict__.setdefault("_fgrp_nofilter", set()).add(did)  # permanent for this chat: ask once
                crashlog.crumb("friend groups %d/%d: %s" % (uid, did, str(err)[:80]))
                st["scan"] = int(st["scan"]) + 1

                def cached(found, d=did):
                    st["scan"] -= 1
                    if found:
                        st["msgs"][d] = found
                    changed(bool(found))
                    pump()
                self._lib_friend_group_from_cache(uid, did, cached)
            if tracks:
                st["msgs"][did] = tracks
            elif not err:
                st["msgs"].pop(did, None)  # scanned fine and nothing there: drop what the stored copy seeded
            with tolerated():
                p._prog_set(pkey, st["n"], st["total"])
            changed(bool(tracks))
            pump()
        if st["done"]:
            return st

        with tolerated():
            p._prog_set(pkey, 0, st["total"])
        with tolerated():
            self._lib_friend_group_seed(uid, st, changed)
        pump()
        return st

    def _lib_friend_group_seed(self, uid, st, changed):
        """Show the tracks found by the last finished scan at once (resolved from the message cache / by id)
        while the fresh scan runs; per-group results replace them as each group finishes."""
        f = self._lib_friend(uid)
        keys = [(int(a), int(b)) for a, b in ((f or {}).get("gk") or ())]
        if not keys:
            return
        tracks = [{"i": k[0], "d": k[1]} for k in keys]

        def got(msgs):
            for m in msgs:
                if m is None:
                    continue
                with tolerated():
                    did = int(m.getDialogId())
                    if did not in st["pending"]:
                        continue  # that group already finished scanning: its fresh result wins
                    st["seeded"].setdefault(did, []).append(m)
            for did, lst in st["seeded"].items():
                if did in st["pending"]:
                    st["msgs"].setdefault(did, lst)
            changed(bool(st["seeded"]))
        st["pending"] = {d for d, _a in st["todo"]}
        st["seeded"] = {}
        def batch(at):
            if at >= len(tracks) or self.p.__dict__.get("_fgrp", {}).get(uid) is not st:
                return

            def ready(msgs):
                got(msgs)
                self.handler.postDelayed(self.Run(lambda: batch(at + 30)), 16)
            self.p._lib_resolve(self.act, tracks[at:at + 30], ready)
        self.handler.post(self.Run(lambda: batch(0)))

    def _lib_friend_group_save(self, uid, st):
        """Remember what the scan found (count, minutes and message ids) so the card and the Groups tab
        are filled again after a restart instead of reading 0."""
        f = self._lib_friend(uid)
        out = self._lib_friend_group_msgs(uid)
        if f is None or (not out and st["errors"]):
            return  # nothing found and some groups refused: keep the last good copy
        f["gn"] = len(out)
        f["gm"] = int(self._lib_message_minutes(out) or 0)
        f["gk"] = [list(k) for k in (self.p._msg_key(m) for m in out[:600]) if k is not None]
        f["gr"] = int(time.time())
        self.p._lib_save()

    def _lib_friend_group_from_cache(self, uid, did, done):
        """This user's tracks from an already loaded group. Each message may come from disk, so the
        chats are read one after another in slices of a few milliseconds per frame."""
        jobs = self.__dict__.setdefault("_fgc_jobs", [])
        jobs.append({"uid": int(uid), "did": int(did), "done": done, "i": 0, "out": [], "msgs": None})
        if len(jobs) == 1:
            self.handler.post(self.Run(self._lib_friend_group_step))

    def _lib_friend_group_step(self):
        jobs = self._fgc_jobs
        job = jobs[0]
        end = time.monotonic() + 0.006
        n = 0
        with tolerated():
            if job["msgs"] is None:
                job["msgs"] = self.p._chat_track_cache.get((job["did"], 0)) or ()
            n = min(len(job["msgs"]), 1500)
        while job["i"] < n and time.monotonic() < end:
            i = job["i"]
            job["i"] = i + 1
            with tolerated():
                m = job["msgs"][i]
                if m is not None and int(getattr(m.messageOwner.from_id, "user_id", 0) or 0) == job["uid"]:
                    job["out"].append(m)
        if job["i"] >= n:
            jobs.pop(0)
            with tolerated():
                job["done"](job["out"])
        if jobs:
            self.handler.postDelayed(self.Run(self._lib_friend_group_step), 16)

    def _lib_friend_group_msgs(self, uid):
        """This user's music from groups, newest first, one entry per file."""
        st = self._lib_group_state(uid)
        if st is None:
            return []
        sig = tuple((d, len(v)) for d, v in st["msgs"].items())
        if st["sig"] == sig:
            return st["out"]
        items = []
        for v in st["msgs"].values():
            for i, m in enumerate(v):
                if m is not None:
                    items.append((self._lib_msg_added(m), i, m))
        items.sort(key=lambda t: (-t[0], t[1]))
        seen, out = set(), []
        for _d, _i, m in items:
            did = None
            with tolerated():
                did = int(m.getDocument().id)
            if did is not None:
                if did in seen:
                    continue
                seen.add(did)
            out.append(m)
        st["sig"], st["out"] = sig, out
        return out

    def _lib_friend_groups_view(self, friend):
        """Music this user sent in the library's group chats (loaded in the background)."""
        p = self.p
        uid = int(friend.get("d", friend.get("id", 0)) or 0)
        acc = int(friend.get("a", 0) or 0)
        name = str(friend.get("n", strings("profile")))
        self._lib_set_selection_context(("friend", uid))
        st = self._lib_friend_group_start(uid)
        busy = not st["done"]
        msgs = self._lib_friend_group_msgs(uid)
        meta = (self._lib_tracks_meta(len(msgs), self._lib_message_minutes(msgs)) if msgs
                else strings("loading_tracks") if busy else strings("no_cached_tracks"))
        self._lib_detail_header(name, meta,
                                lambda: self._lib_go("home"),
                                lambda: self._lib_friend_menu(uid),
                                avatar_did=uid, avatar_acc=acc,
                                sync_action=(lambda: self._lib_friend_rescan(uid, acc), lambda: not st["done"]))
        self._lib_friend_tabs(uid)
        if not msgs:
            if busy:
                self._lib_empty_loading_view(strings("loading_tracks"))
            else:
                err = next(iter((st.get("errors") or {}).values()), "")
                self._lib_empty_state(strings("no_group_music_from_this_user") + ("\n\n(" + err + ")" if err else ""))
            return
        src = ("friend", uid)
        self._lib_detail_actions(
            lambda: p._lib_play_msgs(msgs, "play", name=name, source_key=src),
            lambda: p._lib_play_msgs(msgs, "play", shuffle=True, name=name, source_key=src))

        def row_at(i):
            m = msgs[i]
            on_click = lambda mm=m: p._lib_play_msgs(msgs, "play", start=p._msg_key(mm), name=name, source_key=src)
            return m, None, on_click, (lambda mm=m: self._lib_track_menu(mm))
        self._lib_render_track_rows(len(msgs), row_at)

    def _lib_friend_all_view(self, friend):
        p = self.p
        uid = int(friend.get("d", friend.get("id", 0)) or 0)
        acc = int(friend.get("a", 0) or 0)
        name = str(friend.get("n", strings("profile")))
        pkey, ckey = (acc, uid), (uid, 0)
        self._lib_set_selection_context(("friend", uid))
        profile = p._friend_track_cache.get(pkey)
        shared = p._chat_track_cache.get(ckey)
        if profile is None and pkey in self.__dict__.get("_lib_friend_failed", ()) \
                and pkey not in getattr(self, "lib_friend_loading", ()):
            profile = []
        elif profile is None:
            self._lib_fetch_friend_tracks(uid, self.act)
        failed_keys = self.__dict__.setdefault("_lib_failed", set())
        if shared is None and ckey in failed_keys and ckey not in self.lib_loading:
            shared = []  # already tried and it came back empty/failed: don't refetch on every render
        elif shared is None and ckey not in self.lib_loading:
            self._lib_fetch_chat_tracks(ckey, self.act, lambda _f: None)
        loading = (profile is None or (shared is None and
                   (ckey in self.lib_loading or ckey in self.lib_streams)))
        if shared is None and not loading:
            shared = []
        gst = self._lib_friend_group_start(uid)  # groups load in the background and join the list as they arrive
        merged = None if loading else self._lib_friend_all_merge(profile, shared, self._lib_friend_group_msgs(uid))
        meta = (self._lib_tracks_meta(len(merged), self._lib_message_minutes(merged))
                if merged is not None else strings("loading_tracks"))
        self._lib_detail_header(name, meta,
       lambda: self._lib_go("home"),
       lambda: self._lib_friend_menu(uid),
       avatar_did=uid, avatar_acc=acc,
       sync_action=(lambda: self._lib_friend_rescan(uid, acc),
                    lambda: pkey in getattr(self, "lib_friend_loading", ()) or ckey in self.lib_loading
                    or not gst["done"]))
        self._lib_friend_tabs(uid)
        if merged is None:
            self._lib_empty_loading_view(strings("loading_tracks"))
            return
        src = ("friend", uid)
        self._lib_detail_actions(
       lambda: p._lib_play_msgs(merged, "play", name=name, source_key=src),
       lambda: p._lib_play_msgs(merged, "play", shuffle=True, name=name, source_key=src),
       )
        if not merged:
            self._lib_empty_state(strings("no_public_music_was_found_rescan"))
            return
        def row_at(i):
            m = merged[i]
            on_click = lambda mm=m: p._lib_play_msgs(
          merged, "play", start=p._msg_key(mm), name=name, source_key=src)
            on_more = lambda mm=m: self._lib_track_menu(mm)
            return m, None, on_click, on_more
        self._lib_render_track_rows(len(merged), row_at)

    def _lib_chat_view(self, key, friend=None):
        p = self.p
        key = tuple(key)
        chat = p._lib_chat_entry(key)
        if chat is None:
            self._lib_go("home")
            return
        act = self.act
        self._lib_set_selection_context(("chat", key))
        self.lib_scope = None
        stream = self.lib_streams.get(key)
        cached = p._chat_track_cache.get(key)
        if stream is None and cached is not None and key not in self.lib_loading and \
       bool(p.get_setting("lib_auto_refresh", False)) and p._net_ok() and \
       time.time() - p.__dict__.setdefault("_lib_fresh", {}).get(("c",) + key, 0) > self._LIB_TTL:
            p._chat_track_cache.pop(key, None)
            cached = None
        failed_keys = self.__dict__.setdefault("_lib_failed", set())
        if cached is None and key in failed_keys and key not in self.lib_loading:
            cached = []
        if cached is None and (stream is None or (
       stream.get("mode") == "initial" and key not in self.lib_loading)):
            if stream is None:
                stream = self._lib_stream_begin(key, base=[], mode="initial")
            self._lib_replay = True
            try:
                self._lib_fetch_chat_tracks(
             key, act, on_batch=lambda batch, count, total: self._lib_stream_batch(key, batch, count, total))
            finally:
                self._lib_replay = False
        if stream is not None:
            msgs = stream["display"]
        else:
            msgs = cached
        if msgs is not None and stream is None:
            if len(msgs) < 128:
                self._lib_store_counts(chat, msgs)
            elif chat.get("cm") is None or chat.get("cn") != len(msgs):
                self._lib_store_counts_async(chat, msgs, ("chat", key))
        if stream is not None:
            meta = self._lib_stream_meta_text(stream)
        else:
            if msgs is None:
                meta = strings("loading_tracks")
            else:
                cached_meta = self._lib_cached_meta(chat)
                if cached_meta is not None:
                    meta = cached_meta
                elif len(msgs) >= 128:
                    meta = self._lib_tracks_meta(len(msgs), 0)
                else:
                    meta = self._lib_tracks_meta(len(msgs), self._lib_message_minutes(msgs))
        self._lib_detail_header(chat["n"], meta,
       lambda: self._lib_go("home"),
       (lambda: self._lib_friend_menu(friend)) if friend else (lambda: self._lib_chat_menu(key)),
       avatar_did=chat["d"], avatar_acc=self._lib_chat_account(chat, None if stream is not None else msgs),
       sync_action=(lambda: self._lib_chat_rescan(key), lambda: key in self.lib_loading or key in self.lib_streams))
        if friend:
            self._lib_friend_tabs(friend)
        if msgs is None or (stream is not None and not msgs):
            self._lib_empty_loading_view(strings("loading_tracks"))
            return
        if not msgs and stream is None and friend is None and key not in self.lib_loading and (
                key in p.__dict__.get("_lib_empty", ()) or key not in failed_keys):
            def remove_empty():
                d = p._lib_data()
                snap = (list(d["chats"]), None)
                p._lib_remove_chat(chat["d"], chat["t"])
                self._lib_go("home")
                self._lib_undo_list("chats", snap, strings("removed_n", chat["n"]))
            self._lib_center_cta(("files_music", "msg_filled_data_music", "msg_music", "msg_media"),
                                 strings("no_music_in_this_chat"),
                                 strings("no_music_in_this_chat_text", self._lib_saved_split(chat)[0]),
                                 strings("remove_from_library"), remove_empty)
            return
        shown = msgs
        self.lib_filter_label = None
        acc = self._lib_chat_account(chat, None if stream is not None else msgs)
        qname, qsrc = chat["n"], ("chat", key[0], key[1])
        if key[1] == 0 and stream is None and self._lib_is_forum(key[0], acc):
            try:
                shown = self._lib_topic_tabs(key, msgs, acc)
            except Exception:
                shown = msgs
                self.lib_filter_label = None
            self._lib_apply_filter_meta(shown)
            tsel = self.__dict__.get("lib_topic_sel", {}).get(key, 0)
            if tsel and self.lib_filter_label:
                qname = p._auto_queue_name(key[0], tsel, None, acc) or chat["n"]
                qsrc = ("chat", key[0], tsel)
                self.lib_scope = {"state": ("chat", key), "shown": shown, "name": qname,
             "src": qsrc, "cover": None, "label": self.lib_filter_label, "topic": tsel}
        def play_chat(**kw):
            p._lib_play_msgs(shown, "play", name=qname, source_key=qsrc, **kw)
            self._lib_follow_stream(key, qsrc)
        self._lib_detail_actions(
       lambda: play_chat(),
       lambda: play_chat(shuffle=True),
       )
        if not shown:
            self._lib_empty_state(strings("no_music_in_this_chat"))
            return
        def row_at(i):
            m = shown[i]
            on_click = lambda mm=m, idx=i: play_chat(start=p._msg_key(mm), _start_index=idx)
            on_more = lambda mm=m: self._lib_track_menu(mm)
            return m, None, on_click, on_more
        self._lib_render_track_rows(len(shown), row_at)

    def _lib_friend(self, user_id):
        try:
            uid = int(user_id)
        except Exception:
            return None
        return next((f for f in self.p._lib_data().get("friends", [])
       if int(f.get("d", f.get("id", 0)) or 0) == uid), None)

    def _lib_friend_account(self, friend, messages=None):
        for message in messages or []:
            with tolerated():
                return int(message.currentAccount)
        try:
            return int(friend.get("a", 0) or 0)
        except Exception:
            return 0

    def _lib_fetch_friend_tracks(self, user_id, act, callback=None, force=False):
        p = self.p
        friend = self._lib_friend(user_id)
        if friend is None:
            if callback is not None:
                callback([])
            return
        uid = int(friend.get("d", friend.get("id", 0)) or 0)
        acc = self._lib_friend_account(friend)
        key = (acc, uid)
        cached = p._friend_track_cache.get(key)
        if cached is not None and not force:
            if callback is not None:
                callback(cached)
            return
        waiters = getattr(self, "lib_friend_waiters", None)
        if waiters is None:
            self.lib_friend_waiters = {}
            waiters = self.lib_friend_waiters
        if callback is not None:
            waiters.setdefault(key, []).append(callback)
        busy = getattr(self, "lib_friend_loading", set())
        self.lib_friend_loading = busy
        if key in busy:
            return
        busy.add(key)
        def work():
            error = None
            messages = []
            try:
                acc2, h2 = p._friend_ensure(friend)
                input_user = p._pm_input_user(uid, h2, acc2)
                docs = p._pm_get_saved_music(acc2, input_user, lambda: False, lambda _t: None)
                for index, doc in enumerate(docs):
                    with tolerated():
                        msg = p._pm_synthetic_music_message(acc2, uid, doc, index)
                        if msg is not None:
                            with tolerated():
                                if not bool(msg.isMusic()):
                                    continue
                            messages.append(msg)
            except Exception as e:
                error = str(e)
            def finish():
                busy.discard(key)
                if error == "FRIEND_LOGGED_OUT":
                    self.__dict__.setdefault("_lib_friend_failed", set()).add(key)
                    for fn in waiters.pop(key, []):
                        with tolerated():
                            fn([])
                    if self.lib_state == ("friend", uid):
                        self._lib_render()
                    return
                p._friend_track_cache[key] = messages if error is None else []
                with tolerated():
                    nk = (int(friend.get("a", 0) or 0), uid)
                    if nk != key and error is None:
                        p._friend_track_cache[nk] = messages
                if error is None:
                    friend["r"] = int(time.time())
                    p.__dict__.setdefault("_lib_fresh", {})[("f",) + key] = time.time()
                    friend["cn"] = len(messages)
                    friend["cm"] = self._lib_message_minutes(messages)
                    p._lib_save()
                for fn in waiters.pop(key, []):
                    with tolerated():
                        fn(messages if error is None else [])
                if self.lib_state == ("friend", uid):
                    if error:
                        p._bulletin(strings("couldnt_load_this_profile_playlist"), error=True)
                    self._lib_render()
            try:
                run_on_ui_thread(finish)
            except Exception:
                finish()
        threading.Thread(target=work, daemon=True).start()

    def _lib_friend_forget_empty(self, uid):
        with tolerated():
            ff = self.__dict__.setdefault("_lib_friend_failed", set())
            for k in [k for k in ff if int(k[1]) == int(uid)]:
                ff.discard(k)
        with tolerated():
            self.__dict__.setdefault("_lib_failed", set()).discard((int(uid), 0))
            self.p.__dict__.setdefault("_lib_empty", set()).discard((int(uid), 0))

    def _lib_friend_rescan(self, uid, acc):
        self._lib_friend_forget_empty(uid)
        self._lib_friend_group_start(uid, force=True)
        self.p._friend_gate_reset(uid)
        self.p._friend_track_cache.pop((int(acc or 0), int(uid)), None)
        self._lib_fetch_friend_tracks(uid, self.act, force=True)
        self._lib_render()

    def _lib_friend_menu(self, user_id):
        p, act = self.p, self.act
        friend = self._lib_friend(user_id)
        if friend is None:
            self._lib_go("home")
            return
        uid = int(friend.get("d", friend.get("id", 0)) or 0)
        name = str(friend.get("n", strings("profile")))
        cached = p._friend_track_cache.get((int(friend.get("a", 0) or 0), uid))
        meta = (self._lib_tracks_meta(len(cached), self._lib_message_minutes(cached))
       if cached is not None else strings("profile_playlist"))
        def rescan():
            self._lib_friend_forget_empty(uid)
            p._friend_gate_reset(uid)
            p._friend_track_cache.pop((int(friend.get("a", 0) or 0), uid), None)
            self._lib_fetch_friend_tracks(uid, act, force=True)
            self._lib_render()
        def remove():
            snap = (list(p._lib_data()["friends"]), None)
            p._lib_data()["friends"] = [f for f in p._lib_data()["friends"]
          if int(f.get("d", f.get("id", 0)) or 0) != uid]
            p._friend_track_cache.pop((int(friend.get("a", 0) or 0), uid), None)
            p._lib_save()
            self._lib_go("home")
            self._lib_undo_list("friends", snap, strings("removed_n", name))
        lead = None
        with tolerated():
            lead = self._lib_avatar_tile(uid, int(friend.get("a", 0) or 0), self.dp(48), True)
        p._collection_sheet(
       act, name, meta,
       lambda: self._lib_fetch_friend_tracks(uid, act, lambda found:
       p._lib_play_msgs(found, "next", name=name)),
       lambda: p._lib_add_to_sheet(act, lambda cb: self._lib_fetch_friend_tracks(uid, act, cb), name, name),
       play=lambda: self._lib_fetch_friend_tracks(uid, act, lambda found:
       p._lib_play_msgs(found, "play", name=name, source_key=("friend", uid))),
       select=lambda: self._lib_select_all_menu(),
       select_disabled=not self._lib_on_page("friend", uid),
       exclude=lambda: p._exclude_from_queue(cached, name),
       extras=[
       p._share_playlist_opt(name, lambda cb: self._lib_fetch_friend_tracks(uid, act, cb)),
       (strings("rescan"), strings("refresh_this_users_public_profile_playlist"), False, rescan),
       (strings("open_profile"), strings("view_the_users_telegram_profile"), False,
       lambda: p._open_profile_user(uid, int(friend.get("a", 0) or 0)))],
       danger=[(strings("remove_from_library"), strings("this_only_removes_the_saved_shortcut"), True, remove)],
       header_action=(("msg_viewintopic", "msg_openin", "msg_profile"),
       strings("open_profile"), lambda: p._open_profile_user(uid, int(friend.get("a", 0) or 0))),
       lead=lead)

    def _lib_friend_view(self, user_id):
        p = self.p
        friend = self._lib_friend(user_id)
        if friend is None:
            self._lib_go("home")
            return
        uid = int(friend.get("d", friend.get("id", 0)) or 0)
        acc = int(friend.get("a", 0) or 0)
        name = str(friend.get("n", strings("profile")))
        key = (acc, uid)
        if not p._friend_gate(friend):
            self._lib_set_selection_context(("friend", uid))
            self._lib_detail_header(name, "", lambda: self._lib_go("home"),
                                    lambda: self._lib_friend_menu(uid), avatar_did=uid, avatar_acc=acc,
                                    sync_action=(lambda: self._lib_friend_rescan(uid, acc), lambda: False))
            gs = p._friend_gate_state(uid)
            if gs == "resolving":
                self._lib_empty_loading_view(strings("friend_acct_checking"))
            else:
                self._lib_empty_state(strings("friend_acct_hint_" + ("unreachable" if gs == "unreachable" else "declined")))
            return
        tab = self._lib_friend_tab(uid)
        self._lib_friend_group_start(uid)
        if tab == "shared":
            self._lib_chat_view((uid, 0), friend=uid)
            return
        if tab == "all":
            self._lib_friend_all_view(friend)
            return
        if tab == "groups":
            self._lib_friend_groups_view(friend)
            return
        self._lib_set_selection_context(("friend", uid))
        msgs = p._friend_track_cache.get(key)
        busy_f = getattr(self, "lib_friend_loading", set())
        if msgs is not None and key not in busy_f and \
       bool(p.get_setting("lib_auto_refresh", False)) and \
       time.time() - p.__dict__.setdefault("_lib_fresh", {}).get(("f",) + key, 0) > self._LIB_TTL:
            p._friend_track_cache.pop(key, None)
            msgs = None
        if msgs is not None:
            friend["cn"] = len(msgs)
            friend["cm"] = self._lib_message_minutes(msgs)
        meta = self._lib_tracks_meta(len(msgs), self._lib_message_minutes(msgs)) if msgs is not None else strings("loading_profile_playlist")
        self._lib_detail_header(name, meta,
       lambda: self._lib_go("home"),
       lambda: self._lib_friend_menu(uid),
       avatar_did=uid, avatar_acc=acc,
       sync_action=(lambda: self._lib_friend_rescan(uid, acc),
                    lambda: (int(acc or 0), int(uid)) in getattr(self, "lib_friend_loading", ()) or (int(acc or 0), int(uid)) not in p._friend_track_cache))
        self._lib_friend_tabs(uid)
        if msgs is None and key in self.__dict__.get("_lib_friend_failed", ()) and key not in busy_f:
            self._lib_empty_state(strings("couldnt_load_this_profile_playlist"))  # tried once; rescan retries
            return
        if msgs is None:
            self._lib_empty_loading_view(strings("loading_profile_playlist"))
            self._lib_fetch_friend_tracks(uid, self.act)
            return
        self._lib_detail_actions(
       lambda: p._lib_play_msgs(msgs, "play", name=name, source_key=("friend", uid)),
       lambda: p._lib_play_msgs(msgs, "play", shuffle=True, name=name, source_key=("friend", uid)),
       )
        if not msgs:
            self._lib_empty_state(strings("no_public_music_was_found_rescan"))
            return
        def row_at(i):
            m = msgs[i]
            on_click = lambda mm=m: p._lib_play_msgs(
          msgs, "play", start=p._msg_key(mm), name=name, source_key=("friend", uid))
            on_more = lambda mm=m: self._lib_track_menu(mm)
            return m, None, on_click, on_more
        self._lib_render_track_rows(len(msgs), row_at)

    def _build_lyrics_page(self):
        FL = jclass("android.widget.FrameLayout")
        FLP = jclass("android.widget.FrameLayout$LayoutParams")
        LL = jclass("android.widget.LinearLayout")
        page = FL(self.act)
        self.lyr_sv = jclass("android.widget.ScrollView")(self.act)
        self.lyr_sv.setVerticalScrollBarEnabled(False)
        self.lyr_col = LL(self.act)
        self.lyr_col.setOrientation(1)
        self.lyr_col.setPadding(self.dp(8), self.dp(24), self.dp(8), self.dp(24))
        self.lyr_sv.addView(self.lyr_col, self.LP(-1, -2))
        page.addView(self.lyr_sv, FLP(-1, -1))
        self.lyr_status = self._text("", 14, self.c_sub, gravity=17)
        self.lyr_status.setPadding(self.dp(24), 0, self.dp(24), 0)
        page.addView(self.lyr_status, FLP(-1, -2, 17))
        dp = self.dp
        btn = LL(self.act)
        btn.setOrientation(0)
        btn.setGravity(16)
        btn.setPadding(dp(12), dp(9), dp(16), dp(9))
        self.lyr_btn_bg = jclass("android.graphics.drawable.GradientDrawable")()
        self.lyr_btn_bg.setCornerRadius(float(dp(22)))
        btn.setBackground(self.lyr_btn_bg)
        self.lyr_btn_icon = self._glyph_icon(("msg_current_location", "msg_location"), self.c_accent, pad=0)
        btn.addView(self.lyr_btn_icon, self.LP(dp(18), dp(18)))
        self.lyr_btn_txt = self._text(strings("lyrics_resync"), 14, self.c_accent, bold=True, single=True)
        self.lyr_btn_txt.setPadding(dp(8), 0, 0, 0)
        btn.addView(self.lyr_btn_txt, self.LP(-2, -2))
        btn.setContentDescription(strings("lyrics_resync"))
        with tolerated():
            btn.setElevation(float(dp(6)))
        btn.setOnClickListener(self.Click(lambda v: self._lyr_resync()))
        with tolerated():
            self._press_fx(btn)
        btn.setVisibility(8)
        btn.setAlpha(0.0)
        page.addView(btn, FLP(-2, -2, 81))
        self.lyr_btn = btn
        self.lyr_btn_vis = False
        self.lyr_sel = set()
        self.lyr_sel_mode = False
        self._lyr_build_bar(page, FLP)
        self._lyr_build_search(page, FLP)
        self.lyr_inset = None
        self.lyr_free = False
        self.lyr_touch = False
        self.lyr_moved = False
        self.lyr_down_y = 0.0
        self.lyr_last_user = 0.0
        self.lyr_last_y = 0
        self.lyr_anim = None
        self.lyr_coloranim = {}
        self._lyr_slop = float(int(jclass("android.view.ViewConfiguration").get(self.act).getScaledTouchSlop()))
        self.lyr_sv.setOnTouchListener(self.Touch(self._lyr_touch))
        self.lyr_sv.addOnLayoutChangeListener(_layoutchg_proxy()(self._lyr_sync_insets))
        self.lyr_run = self.Run(self._lyr_tick)
        self._lyr_running = False
        self.lyr_key = None
        self.lyr_data = None
        self.lyr_views = []
        self.lyr_active = -1
        self.lyr_word = -1
        self.lyr_stale = 0.0
        self.lyr_token = 0
        self.lyr_off = 0
        from ..lyrics_live import store as _lyr_store
        self.lyr_cache = _lyr_store(self.p)
        return page
