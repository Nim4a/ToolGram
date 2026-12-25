import json
import os
import threading
import time
from datetime import date, datetime, timedelta
from ..compat import find_class, run_on_ui_thread
from ..safe import tolerated
from elyx import strings

_TICK_S = 5.0
_MIN_PLAY_MS = 30000
_KEEP_DAYS = 400
_SAVE_EVERY_S = 60
_FILE = "smq_stats.json"
MOST_PLAYED_COUNTS = (25, 50, 100, 200, 500)
RANGES = (("1d", 1), ("7d", 7), ("30d", 30), ("365d", 365), ("all", 0))


def _ck(t):
    x = t.get("x")
    return "x%d" % int(x) if x else "m%d_%d" % (int(t["d"]), int(t["i"]))


def _day(d=None):
    return (d or date.today()).strftime("%Y%m%d")


class _PluginStats:
    """Listening stats: one JSON file, counters only (no per-play log).

    trk: ck -> track dict + "n" plays + "ms" listened ms
    days: YYYYMMDD -> {ck: [plays, ms]}  (powers day/week/month/year ranges; pruned after _KEEP_DAYS)
    hrs: YYYYMMDD -> [24 x listened ms]  (hourly chart + peak hour; pruned with days)
    """

    _st = None
    _st_dirty = False
    _st_ver = 0
    _st_alive = False
    _st_cur = None
    _st_lock = threading.Lock()
    _st_saved_t = 0.0

    # ---------- storage ----------
    def _st_path(self):
        ctx = find_class("org.telegram.messenger.ApplicationLoader").applicationContext
        return os.path.join(str(ctx.getFilesDir().getAbsolutePath()), _FILE)

    def _st_data(self):
        if self._st is None:
            d = {}
            with tolerated():
                with open(self._st_path(), "r", encoding="utf-8") as fh:
                    d = json.load(fh)
            if not isinstance(d, dict):
                d = {}
            d.setdefault("trk", {})
            d.setdefault("days", {})
            d.setdefault("hrs", {})
            d.setdefault("rec", [])
            self._st = d
        return self._st

    def _st_save(self, force=False):
        if not self._st_dirty:
            return
        now = time.time()
        if not force and now - self._st_saved_t < _SAVE_EVERY_S:
            return
        with self._st_lock:
            try:
                path = self._st_path()
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(self._st_data(), fh, separators=(",", ":"))
                os.replace(tmp, path)
                self._st_dirty = False
                self._st_saved_t = now
            except Exception:
                pass

    def _st_prune(self):
        d = self._st_data()
        cut = _day(date.today() - timedelta(days=_KEEP_DAYS))
        for k in [k for k in d["days"] if k < cut]:
            del d["days"][k]
        for k in [k for k in d["hrs"] if k < cut]:
            del d["hrs"][k]

    # ---------- tracking ----------
    def _st_start(self):
        if self._st_alive:
            return
        self._st_alive = True

        def loop():
            while self._st_alive:
                time.sleep(_TICK_S)
                if self._st_alive:
                    with tolerated():
                        run_on_ui_thread(self._st_tick)

        threading.Thread(target=loop, daemon=True, name="smq-stats-tick").start()

    def _st_stop(self):
        self._st_alive = False
        with tolerated():
            self._st_flush_cur()
            self._st_save(True)

    def _st_tick(self):
        if not bool(self.get_setting("listening_stats", True)):
            return
        now = time.monotonic()
        mc = self._get_mc()
        pm = mc.getPlayingMessageObject() if mc is not None else None
        cur = self._st_cur
        if pm is None or not bool(pm.isMusic()):
            self._st_flush_cur()
            return
        key = self._msg_key(pm)
        if key is None:
            return
        if cur is None or cur["key"] != key:
            self._st_flush_cur()
            cur = self._st_cur = {"key": key, "t": now, "ms": 0, "counted": 0, "plays": 0, "pend": 0,
                                  "track": self._lib_track(pm), "dur": int(pm.getDuration()) * 1000}
            self._st_recent(cur["track"])
        if not bool(mc.isMessagePaused()):
            cur["ms"] += int(min(now - cur["t"], _TICK_S * 2) * 1000)
            cur["pend"] += int(min(now - cur["t"], _TICK_S * 2) * 1000)
        cur["t"] = now
        need = max(5000, min(_MIN_PLAY_MS, cur["dur"] // 2 if cur["dur"] else _MIN_PLAY_MS))
        # One play once `need` ms were heard; another only after a whole extra listen of the track
        # (a loop / replay). Before, every `need` ms counted, so a 1 h podcast scored ~120 plays.
        if cur["plays"]:
            need = max(need, cur["dur"] or 180000)
        if cur["ms"] - cur["counted"] >= need:
            cur["plays"] += 1
            cur["counted"] = cur["ms"]
            self._st_commit(cur["track"], 1, cur["pend"])
            cur["pend"] = 0

    def _st_recent(self, t):
        """Most recent first, one entry per track, newest 30 kept."""
        d = self._st_data()
        k = _ck(t)
        rec = [r for r in d["rec"] if _ck(r) != k]
        rec.insert(0, {kk: t[kk] for kk in ("i", "d", "t", "a", "s", "x") if kk in t})
        d["rec"] = rec[:30]
        self._st_dirty = True
        self._st_save()

    def _st_flush_cur(self):
        cur, self._st_cur = self._st_cur, None
        if cur is not None and cur["pend"] > 0:
            self._st_commit(cur["track"], 0, cur["pend"])

    def _st_commit(self, t, plays, ms):
        d = self._st_data()
        k = _ck(t)
        row = d["trk"].get(k)
        if row is None:
            row = d["trk"][k] = {kk: t[kk] for kk in ("i", "d", "t", "a", "s", "x") if kk in t}
            row["n"], row["ms"] = 0, 0
        else:
            row.update({kk: t[kk] for kk in ("i", "d") if kk in t})
        row["n"] += plays
        row["ms"] += ms
        day = d["days"].setdefault(_day(), {})
        v = day.setdefault(k, [0, 0])
        v[0] += plays
        v[1] += ms
        if ms:
            h = d["hrs"].setdefault(_day(), [0] * 24)
            h[datetime.now().hour] += ms
        self._st_dirty = True
        self._st_ver += 1
        if plays and len(d["days"]) % 50 == 0:
            self._st_prune()
        self._st_save()

    def _st_remove_track(self, t):
        """Drop one track from every counter (totals, per-day rows, recents). Returns an undo snapshot."""
        d = self._st_data()
        k = _ck(t)
        cur = self._st_cur
        if cur is not None and _ck(cur["track"]) == k:
            cur["pend"] = 0  # time heard so far on the playing track must not come back on flush
        row = d["trk"].pop(k, None)
        days = {}
        for dk, rows in d["days"].items():
            if k in rows:
                days[dk] = rows.pop(k)
        for dk in [dk for dk, rows in d["days"].items() if not rows]:
            del d["days"][dk]
        rec = [r for r in d["rec"] if _ck(r) == k]
        d["rec"] = [r for r in d["rec"] if _ck(r) != k]
        if row is None and not days and not rec:
            return None
        self._st_dirty = True
        self._st_ver += 1
        self._st_save(True)
        return {"k": k, "row": row, "days": days, "rec": rec}

    def _st_restore_track(self, snap):
        d = self._st_data()
        k = snap["k"]
        row = snap.get("row")
        if row is not None:
            cur = d["trk"].get(k)
            if cur is None:
                d["trk"][k] = row
            else:  # played again since it was removed: add the old counts back on top
                cur["n"] += row.get("n", 0)
                cur["ms"] += row.get("ms", 0)
        for dk, v in snap.get("days", {}).items():
            o = d["days"].setdefault(dk, {}).setdefault(k, [0, 0])
            o[0] += v[0]
            o[1] += v[1]
        for r in reversed(snap.get("rec", [])):
            if all(_ck(x) != k for x in d["rec"]):
                d["rec"].append(r)
        self._st_dirty = True
        self._st_ver += 1
        self._st_save(True)

    # ---------- queries ----------
    def _st_totals(self, days, span=None):
        """Return {ck: [plays, ms]} for the last `days` days (0 = all time), or for span=(first, last) YYYYMMDD."""
        d = self._st_data()
        if span:
            out = {}
            for dk, rows in d["days"].items():
                if span[0] <= dk <= span[1]:
                    for k, (n, ms) in rows.items():
                        o = out.setdefault(k, [0, 0])
                        o[0] += n
                        o[1] += ms
            return out
        if not days:
            return {k: [r["n"], r["ms"]] for k, r in d["trk"].items() if r["n"] or r["ms"]}
        cut = _day(date.today() - timedelta(days=days - 1))
        out = {}
        for dk, rows in d["days"].items():
            if dk >= cut:
                for k, (n, ms) in rows.items():
                    o = out.setdefault(k, [0, 0])
                    o[0] += n
                    o[1] += ms
        return out

    def _st_summary(self, days, limit=5, span=None):
        tot = self._st_totals(days, span)
        trk = self._st_data()["trk"]
        tracks, artists = [], {}
        plays = ms = 0
        for k, (n, m) in tot.items():
            r = trk.get(k)
            if r is None:
                continue
            plays += n
            ms += m
            if n:
                tracks.append((n, m, r))
                a = (r.get("a") or "").strip()
                if a:
                    e = artists.setdefault(a.lower(), [a, 0, 0])
                    e[1] += n
                    e[2] += m
        chats = {}
        for n, m, r in tracks:
            try:
                e = chats.setdefault(int(r.get("d")), [int(r.get("d")), 0, 0])
                e[1] += n
                e[2] += m
            except Exception:
                pass
        tracks.sort(key=lambda x: (-x[0], -x[1]))
        top_chats = sorted(chats.values(), key=lambda e: (-e[1], -e[2]))[:limit]
        top_artists = sorted(artists.values(), key=lambda e: (-e[1], -e[2]))[:limit]
        return {"plays": plays, "ms": ms, "tracks": tracks[:limit], "artists": top_artists,
                "chats": top_chats, "albums": self._st_albums(tracks, limit), "unique": len(tracks), "n_artists": len(artists)}

    def _st_all_plays(self):
        """All-time plays: ({artist casefold: plays}, {dialog id: plays})."""
        trk = self._st_data()["trk"]
        art, chat = {}, {}
        for r in trk.values():
            n = int(r.get("n") or 0)
            if not n:
                continue
            a = (r.get("a") or "").strip().casefold()
            if a:
                art[a] = art.get(a, 0) + n
            try:
                d = int(r.get("d"))
                chat[d] = chat.get(d, 0) + n
            except Exception:
                pass
        return art, chat

    def _st_day_ms(self):
        """{YYYYMMDD: listened ms} for every tracked day."""
        return {dk: sum(v[1] for v in rows.values()) for dk, rows in self._st_data()["days"].items()}

    def _st_extra(self, days):
        """Active days, avg per active day, streaks, peak hour, chart bars for the range."""
        dm = self._st_day_ms()
        today = date.today()
        cut = _day(today - timedelta(days=days - 1)) if days else ""
        inr = {k: v for k, v in dm.items() if k >= cut and v > 0}
        active = len(inr)
        span = days if days else max(1, ((today - datetime.strptime(min(inr), "%Y%m%d").date()).days + 1) if inr else 1)
        total = sum(inr.values())
        # streaks over all data
        keys = sorted(k for k, v in dm.items() if v > 0)
        best = run = 0
        prev = None
        for k in keys:
            dt = datetime.strptime(k, "%Y%m%d").date()
            run = run + 1 if prev is not None and (dt - prev).days == 1 else 1
            best = max(best, run)
            prev = dt
        cur = 0
        d0 = today if _day(today) in dm and dm[_day(today)] > 0 else today - timedelta(days=1)
        while dm.get(_day(d0), 0) > 0:
            cur += 1
            d0 -= timedelta(days=1)
        # peak hour
        hrs = [0] * 24
        for dk, arr in self._st_data()["hrs"].items():
            if dk >= cut:
                for i, v in enumerate(arr[:24]):
                    hrs[i] += v
        peak = max(range(24), key=lambda i: hrs[i]) if any(hrs) else None
        # chart
        if days == 1:
            labels = ["%02d" % h for h in range(24)]
            vals = list(self._st_data()["hrs"].get(_day(), [0] * 24))
            vals += [0] * (24 - len(vals))
            ticks = {0: "00", 6: "06", 12: "12", 18: "18", 23: "23"}
            keys = [None] * 24
            names = ["%02d:00" % h for h in range(24)]
        elif 0 < days <= 31:
            ds = [today - timedelta(days=i) for i in range(days - 1, -1, -1)]
            labels = [x.strftime("%d") for x in ds]
            vals = [dm.get(_day(x), 0) for x in ds]
            step = 1 if days <= 7 else 5
            ticks = {i: labels[i] for i in range(0, len(ds), step)}
            if days <= 7:
                ticks = {i: ds[i].strftime("%a")[:2] for i in range(len(ds))}
            keys = [(_day(x), _day(x)) for x in ds]
            names = [x.strftime("%a, %d %b") for x in ds]
        else:
            months = []
            y, m = today.year, today.month
            for _ in range(12):
                months.append((y, m))
                m -= 1
                if m == 0:
                    y, m = y - 1, 12
            months.reverse()
            agg = {}
            for k, v in dm.items():
                agg[k[:6]] = agg.get(k[:6], 0) + v
            vals = [agg.get("%04d%02d" % ym, 0) for ym in months]
            labels = ["%02d" % ym[1] for ym in months]
            ticks = {i: labels[i] for i in range(len(labels))}
            keys = [("%04d%02d01" % ym, "%04d%02d31" % ym) for ym in months]
            names = [datetime(ym[0], ym[1], 1).strftime("%b %Y") for ym in months]
        return {"active": active, "avg_ms": total // max(1, active), "avg_day_ms": total // max(1, span),
                "best": best, "cur": cur, "peak": peak, "vals": vals, "ticks": ticks,
                "keys": keys, "names": names}

    def _st_albums(self, tracks, limit):
        """Albums come from the per-artist iTunes cache (a["al"]); only artists that have one count."""
        arts = self._lib_data().get("artists", {})
        if not isinstance(arts, dict) or not arts:
            return []
        from ..editor.library_ext import _QueueEditorLibraryExt as _E
        by_artist = {}
        for a in arts.values():
            if isinstance(a, dict) and a.get("al"):
                by_artist[str(a.get("n", "")).strip().lower()] = a
        out = {}
        for n, _m, r in tracks:
            a = by_artist.get((r.get("a") or "").strip().lower())
            if a is None:
                continue
            alb = a["al"].get(_E._album_norm(r.get("t"), a.get("n", "")))
            if alb:
                e = out.setdefault((a.get("n", ""), alb), [alb, a.get("n", ""), 0, a])
                e[2] += n
        return sorted(out.values(), key=lambda e: -e[2])[:limit]

    def _st_top_tracks(self, count, days=0):
        tot = self._st_totals(days)
        trk = self._st_data()["trk"]
        rows = sorted(((v[0], v[1], k) for k, v in tot.items() if v[0] and k in trk),
                      key=lambda x: (-x[0], -x[1]))[:max(1, int(count))]
        out = []
        for _n, _m, k in rows:
            r = trk[k]
            out.append({kk: r[kk] for kk in ("i", "d", "t", "a", "s", "x") if kk in r})
        return out

    # ---------- smart playlists (Most Played now, Your Mix later) ----------
    def _smart_specs(self):
        """(playlist id, display name, generator) - generator(plugin) -> [track dicts] or None to hide.

        To add a generated playlist (e.g. Your Mix), append a spec; _smart_sync materializes it."""
        return [
            ("most_played", strings("most_played"), self._smart_most_played),
            ("your_mix", strings("your_mix"), self._smart_your_mix),
        ]

    def _smart_most_played(self):
        n = MOST_PLAYED_COUNTS[max(0, min(len(MOST_PLAYED_COUNTS) - 1, int(self.get_setting("most_played_count", 2))))]
        return self._st_top_tracks(n) or None

    def _smart_your_mix(self):
        return None  # recommender plugs in here; return a list of track dicts to show the playlist

    def _smart_sync(self):
        """Create/refresh/remove generated playlists. Cheap: skipped unless stats or settings changed."""
        sig = (self._st_ver, int(self.get_setting("most_played_count", 2)),
               bool(self.get_setting("listening_stats", True)))
        if self.__dict__.get("_smart_sig") == sig:
            return
        self._smart_sig = sig
        d = self._lib_data()
        pls = d["playlists"]
        changed = False
        off = d.get("smart_off") or []
        for pid, name, gen in self._smart_specs():
            if pid in off:
                continue
            tracks = None
            with tolerated():
                tracks = gen() if sig[2] else None
            cur = next((p for p in pls if p.get("id") == pid), None)
            if not tracks:
                if cur is not None:
                    pls.remove(cur)
                    changed = True
                continue
            if cur is None:
                cur = {"id": pid, "name": name, "tracks": [], "created": int(time.time()), "smart": 1}
                at = 0
                for i, x in enumerate(pls):
                    if x.get("id") in ("downloaded", "profile") or str(x.get("name", "")).strip().lower() == "liked songs":
                        at = max(at, i + 1)
                pls.insert(at, cur)
                changed = True
            same = [(t["i"], t["d"]) for t in cur["tracks"]] == [(t["i"], t["d"]) for t in tracks]
            if not same:
                cur["tracks"] = tracks  # name stays whatever the user set
                changed = True
        if changed:
            self._lib_save()
