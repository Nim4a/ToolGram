"""Local music: audio files stored on the phone, listed in Library > Local.

A local track is a plain library track dict {"i", "d": LOCAL_DID, "lf": path, "t", "a", "s"}; playback reuses
_local_message (the same path-based message the Downloaded Songs list uses). Nothing is uploaded or modified.
"""
import json
import os
import threading
import time
import zlib

from elyx import strings

from ..compat import find_class, get_last_fragment, jclass, run_on_ui_thread
from .. import fsio
from ..native_sheets import _NativeSheet
from ..safe import tolerated

LOCAL_DID = 7770000001
ALL_PATH = "__all__"
SMALL_PATH = "__small__"
_EXTS = (".mp3", ".m4a", ".flac", ".ogg", ".wav", ".aac", ".wma", ".mpga")
_INDEX = "musicplus_local_v1.json"


def _perm_name():
    try:
        sdk = int(jclass("android.os.Build$VERSION").SDK_INT)
    except Exception:
        sdk = 30
    return "android.permission.READ_MEDIA_AUDIO" if sdk >= 33 else "android.permission.READ_EXTERNAL_STORAGE"


class _PluginLocalMusic:
    # ---- settings -------------------------------------------------------------------------------------------
    def _local_enabled(self):
        return bool(self.get_setting("local_music_enabled", False))

    def _local_excluded(self):
        try:
            raw = self.get_setting("local_excluded_folders", "[]")
            vals = json.loads(raw) if isinstance(raw, str) else raw
            return set(str(x) for x in (vals or []))
        except Exception:
            return set()

    def _local_set_excluded(self, vals):
        self.set_setting("local_excluded_folders", json.dumps(sorted(set(vals))))
        self._local_artists_sync()

    def _local_exclude_folder(self, path):
        ex = self._local_excluded()
        ex.add(str(path))
        self._local_set_excluded(ex)

    def _local_restore_folder(self, path):
        ex = self._local_excluded()
        ex.discard(str(path))
        self._local_set_excluded(ex)

    # ---- storage / permission -----------------------------------------------------------------------------
    def _local_has_permission(self):
        try:
            ctx = find_class("org.telegram.messenger.ApplicationLoader").applicationContext
            return int(ctx.checkSelfPermission(_perm_name())) == 0
        except Exception:
            return False

    def _local_index_path(self):
        ctx = find_class("org.telegram.messenger.ApplicationLoader").applicationContext
        return os.path.join(str(ctx.getFilesDir().getAbsolutePath()), _INDEX)

    def _local_data(self):
        c = self.__dict__.get("_local_cache")
        if c is None:
            c = {"folders": [], "scanned": 0}
            with tolerated():
                with open(self._local_index_path(), "r", encoding="utf-8") as fh:
                    d = json.load(fh)
                if isinstance(d, dict) and isinstance(d.get("folders"), list):
                    c = d
            self._local_cache = c
        return c

    def _local_save(self):
        with tolerated():
            with fsio.atomic(self._local_index_path(), "w", encoding="utf-8") as fh:
                json.dump(self._local_data(), fh, separators=(",", ":"))

    def _local_visible_folders(self):
        ex = self._local_excluded()
        out = [f for f in self._local_data().get("folders", []) if f.get("p") not in ex and f.get("tr")]
        out.sort(key=lambda f: str(f.get("n", "")).casefold())
        return out

    def _local_small_max(self):
        try:
            return (0, 2, 3, 5, 10)[int(self.get_setting("local_small_max", 1))]
        except Exception:
            return 2

    def _local_small_folders(self):
        mx = self._local_small_max()
        small = [f for f in self._local_visible_folders() if mx and len(f["tr"]) <= mx]
        return small if len(small) >= 2 else []

    def _local_virtual(self, path, real=None, small=None):
        """Virtual folders: ALL_PATH (every visible folder) and SMALL_PATH (the merged small ones). Their track
        rows carry the absolute file path in r[1]."""
        real = self._local_visible_folders() if real is None else real
        if path == ALL_PATH:
            src, name = real, strings("local_all_files")
        elif path == SMALL_PATH:
            src = self._local_small_folders() if small is None else small
            name = strings("local_small_folders")
            if not src:
                return None
        else:
            return None
        rows = [[r[0], str(f["p"]) + os.sep + str(r[1]), r[2], r[3], r[4]] for f in src for r in f["tr"]]
        if not rows:
            return None
        return {"n": name, "p": path, "tr": rows, "virtual": 1, "nf": len(src)}

    def _local_list_folders(self):
        """What the Library lists: All local files first, then the big folders and the merged small-folders entry."""
        real = self._local_visible_folders()
        small = self._local_small_folders()
        sp = {f["p"] for f in small}
        out = [f for f in real if f["p"] not in sp]
        if small:
            out.append(self._local_virtual(SMALL_PATH, real, small))
        allf = self._local_virtual(ALL_PATH, real)
        return allf, out

    def _local_folder(self, path):
        if path in (ALL_PATH, SMALL_PATH):
            return self._local_virtual(path)
        return next((f for f in self._local_data().get("folders", []) if f.get("p") == path), None)

    def _local_tracks(self, folder):
        v = bool(folder.get("virtual"))
        return [{"i": int(r[0]), "d": LOCAL_DID, "lf": str(r[1]) if v else str(folder["p"]) + os.sep + str(r[1]),
                 "t": r[2], "a": r[3], "s": int(r[4]), "tg": 1} for r in folder.get("tr", [])]

    def _local_all_tracks(self):
        out = []
        for f in self._local_visible_folders():
            out += self._local_tracks(f)
        return out

    def _local_path_for(self, mid):
        idx = self.__dict__.get("_local_idx")
        if idx is None or self.__dict__.get("_local_idx_sig") != self._local_data().get("scanned"):
            idx = {}
            for f in self._local_data().get("folders", []):
                for r in f.get("tr", []):
                    idx[int(r[0])] = str(f["p"]) + os.sep + str(r[1])
            self._local_idx, self._local_idx_sig = idx, self._local_data().get("scanned")
        return idx.get(int(mid), "")

    def _local_msg(self, t):
        k = (int(t["i"]), int(t["d"]))
        m = self._msg_cache.get(k)
        if m is None:
            m = self._local_message(t)
            if m is not None:
                self._msg_cache[k] = m
        return m

    def _is_storage_msg(self, m):
        """True for phone-only tracks. Besides the registered message keys, match by file path so copies of a
        local track that reached a playlist/queue through another route are still recognised."""
        with tolerated():
            did, mid = int(m.getDialogId()), int(m.getId())
            keys = self.__dict__.setdefault("_local_msg_keys", set())
            if did == LOCAL_DID or (mid, did) in keys:
                return True
            pth = ""
            with tolerated():
                pth = str(m.messageOwner.attachPath or "")
            if pth and pth == self._local_path_for(mid):
                keys.add((mid, did))
                return True
        return False

    # ---- scanning -----------------------------------------------------------------------------------------
    def _local_scan(self, done=None):
        if self.__dict__.get("_local_busy"):
            return
        self._local_busy = True

        def finish(n_tracks, n_folders, ok):
            self._local_busy = False
            with tolerated():
                self._local_artists_sync()
            if done is not None:
                with tolerated():
                    done(n_tracks, n_folders, ok)

        def work():
            folders, ok = {}, False
            with tolerated():
                skip = []
                FL = find_class("org.telegram.messenger.FileLoader")
                for kind in (FL.MEDIA_DIR_DOCUMENT, FL.MEDIA_DIR_AUDIO):
                    with tolerated():
                        skip.append(str(FL.getDirectory(kind).getAbsolutePath()))
                ctx = find_class("org.telegram.messenger.ApplicationLoader").applicationContext
                uri = jclass("android.provider.MediaStore$Audio$Media").EXTERNAL_CONTENT_URI
                cur = ctx.getContentResolver().query(uri, None, "is_music != 0", None, None)
                if cur is not None:
                    ok = True
                    ci = {n: int(cur.getColumnIndex(n)) for n in ("_data", "title", "artist", "duration")}
                    while cur.moveToNext():
                        with tolerated():
                            path = str(cur.getString(ci["_data"]) or "")
                            low = path.lower()
                            if not path or not low.endswith(_EXTS):
                                continue
                            if any(path.startswith(s) for s in skip):
                                continue
                            parent, name = os.path.split(path)
                            title = str(cur.getString(ci["title"]) or "").strip() or os.path.splitext(name)[0]
                            artist = str(cur.getString(ci["artist"]) or "").strip()
                            if artist.lower() == "<unknown>":
                                artist = ""
                            dur = int(cur.getLong(ci["duration"]) or 0) // 1000
                            mid = (zlib.crc32(path.encode("utf-8")) & 0x7FFFFFFF) or 1
                            f = folders.setdefault(parent, {"p": parent, "n": os.path.basename(parent) or parent, "tr": []})
                            f["tr"].append([mid, name, title, artist, dur])
                    cur.close()

            def apply():
                if ok:
                    data = self._local_data()
                    data["folders"] = sorted(folders.values(), key=lambda f: f["n"].casefold())
                    data["scanned"] = int(time.time())
                    self._local_save()
                finish(sum(len(f["tr"]) for f in folders.values()), len(folders), ok)
            try:
                run_on_ui_thread(apply)
            except Exception:
                apply()
        threading.Thread(target=work, daemon=True).start()

    # ---- consent + permission ---------------------------------------------------------------------------
    def _local_enable(self, act, after=None):
        """Permission, then the first scan. The flag is only set once audio access is granted."""
        def go():
            self.set_setting("local_music_enabled", True)
            self._bulletin(strings("local_scanning"))

            def done(n, nf, ok):
                self._bulletin(strings("local_scan_done", n, nf) if n else strings("local_none_found"), error=not ok)
                if after is not None:
                    after()
            self._local_scan(done)
        if self._local_has_permission():
            go()
            return
        try:
            act.requestPermissions([_perm_name()], 7771)
        except Exception:
            self._bulletin(strings("local_permission_needed"), error=True)
            return
        self._bulletin(strings("local_permission_needed"))
        tries = [0]

        def poll():
            tries[0] += 1
            if self._local_has_permission():
                go()
            elif tries[0] < 40:
                self._post(poll, 1000)
        self._post(poll, 1000)

    def _local_consent(self, act, after=None):
        """Ask before any local file is listed."""
        try:
            sh = _NativeSheet(act, strings("local_consent_title"), strings("local_music_sub"))
            body = sh.text(strings("local_consent_body"), 15, sh.c_text, False, 3)
            body.setPadding(sh.dp(24), sh.dp(8), sh.dp(24), sh.dp(16))
            sh.body.addView(body, sh.LP(-1, -2))
            sh.primary_button(strings("local_allow"), lambda: (sh.dlg.dismiss(), self._local_enable(act, after)))
            sh.secondary_row((strings("local_not_now"), sh.dlg.dismiss))
            sh.fit()
            sh.show()
        except Exception:
            self._bulletin(strings("couldnt_open_the_chat"), error=True)

    def _local_disable(self):
        self.set_setting("local_music_enabled", False)
        self._local_artists_sync()

    # ---- artists ------------------------------------------------------------------------------------------
    def _local_artist_counts(self):
        out = {}
        if not self._local_enabled():
            return out
        for f in self._local_visible_folders():
            for r in f.get("tr", []):
                name = str(r[3] or "").strip()
                if not name:
                    continue
                k = name.casefold()
                n0, c0 = out.get(k, (name, 0))
                out[k] = (n0, c0 + 1)
        return out

    def _local_artist_msgs(self, target):
        """Messages for local tracks by this artist (key already casefolded)."""
        if not self._local_enabled():
            return []
        out = []
        for f in self._local_visible_folders():
            rows = [r for r in f.get("tr", []) if str(r[3] or "").strip().casefold() == target]
            if not rows:
                continue
            for t in self._local_tracks(dict(f, tr=rows)):
                m = self._local_msg(t)
                if m is not None:
                    out.append(m)
        return out

    def _local_artists_sync(self):
        """Local-only artists live in the artist list as quick entries ("loc"); drop them when nothing local backs them."""
        with tolerated():
            ad = self._lib_data().setdefault(
                "artists", {"list": [], "scanned": 0, "sort": "count", "desc": True})
            counts = self._local_artist_counts()
            keep = [a for a in ad["list"] if not (a.get("loc") and a.get("k") not in counts)]
            have = {a.get("k") for a in keep}
            for k, (name, c) in counts.items():
                if k not in have:
                    keep.append({"k": k, "n": name, "c": c, "q": 1, "loc": 1})
                    have.add(k)
                else:
                    for a in keep:
                        if a.get("k") == k and a.get("loc"):
                            a["c"] = c
            ad["list"] = keep
            self._lib_save()
            ed = self.__dict__.get("_editor")
            if ed is not None and getattr(ed, "lib_state", None) and ed.lib_state[0] in ("home", "artist", "local"):
                run_on_ui_thread(ed._lib_render)

