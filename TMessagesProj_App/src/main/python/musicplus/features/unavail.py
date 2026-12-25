import json
import threading
import time

from ..compat import find_class, get_last_fragment, jclass, run_on_ui_thread
from ..android import _proxy
from ..sheets import _jc
from ..safe import tolerated
from elyx import strings

_IGN_KEY = "unavail_ignore_v1"
_IGN_MAX = 500
_SWEEP_GAP = 30.0


class _PluginUnavail:
    """Two kinds of unavailable track, each explained in a dialog with Clear / Ignore.

    "gone"   : the message was deleted, restricted, or is too old to load (or the saved file vanished).
    "access" : this device can't reach the chat any more (account logged out, chat left or banned).
    """

    # ---- classification -------------------------------------------------

    def _unavail_chat_entry(self, did):
        with tolerated():
            d = self._lib_data()
            for c in d["chats"]:
                if int(c["d"]) == int(did):
                    return c
            for f in d["friends"]:
                if int(f.get("d", f.get("id", 0)) or 0) == int(did):
                    return f
        return None

    def _unavail_info(self, t=None, m=None):
        """{"kind": "gone"|"access", "why": str} for a track dict and/or resolved message."""
        did, acc = 0, None
        with tolerated():
            did = int(m.getDialogId()) if m is not None else int((t or {}).get("d", 0) or 0)
        if m is not None:
            with tolerated():
                acc = int(m.currentAccount)
        if acc is None:
            ent = self._unavail_chat_entry(did)
            if ent is not None:
                with tolerated():
                    acc = int(ent.get("a", 0) or 0)
        lf = str((t or {}).get("lf") or "")
        if lf:
            with tolerated():
                f = jclass("java.io.File")(lf)
                if not bool(f.exists()):
                    par = f.getParentFile()
                    return {"kind": "gone",
                            "why": "file_missing" if par is not None and bool(par.exists()) else "storage_missing"}
        if acc is not None:
            with tolerated():
                if not self._acc_live(acc):
                    return {"kind": "access", "why": "logged_out"}
            if did < 0:
                with tolerated():
                    chat = find_class("org.telegram.messenger.MessagesController").getInstance(acc).getChat(-did)
                    from .. import availability as _av
                    if chat is not None and _av.lost_access(chat):
                        banned = "Forbidden" in _av._name(chat) or bool(getattr(chat, "kicked", False))
                        return {"kind": "access", "why": "banned" if banned else "left"}
        if m is not None:
            with tolerated():
                from .. import availability as _av
                if bool(getattr(m, "isRestrictedMessage", False)) or _av.restricted_reason(
                        getattr(m.messageOwner, "restriction_reason", None)):
                    return {"kind": "gone", "why": "restricted"}
        return {"kind": "gone", "why": "deleted"}

    def _unavail_text(self, info):
        """(title, explanation, fix) strings for one classified track."""
        why = info["why"]
        return (strings("unavail_title_" + info["kind"]),
                strings("unavail_cause_" + why),
                strings("unavail_fix_" + why))

    # ---- ignore list ----------------------------------------------------

    def _unavail_ignored(self):
        ig = self.__dict__.get("_unavail_ign")
        if ig is None:
            ig = []
            with tolerated():
                ig = list(json.loads(self.get_setting(_IGN_KEY, "") or "[]"))
            self._unavail_ign = ig
        return ig

    @staticmethod
    def _unavail_tag(t):
        return "%d:%d" % (int(t["i"]), int(t["d"]))

    def _unavail_ignore(self, tracks):
        ig = self._unavail_ignored()
        for t in tracks:
            tag = self._unavail_tag(t)
            if tag not in ig:
                ig.append(tag)
        del ig[:max(0, len(ig) - _IGN_MAX)]
        with tolerated():
            self.set_setting(_IGN_KEY, json.dumps(ig, separators=(",", ":")))

    def _unavail_is_ignored(self, t):
        return self._unavail_tag(t) in self._unavail_ignored()

    # ---- removal --------------------------------------------------------

    def _unavail_clear(self, pid, tracks):
        pl = self._lib_pl(pid)
        if pl is None:
            return 0
        drop = {id(t) for t in tracks}
        keys = {(int(t["i"]), int(t["d"])) for t in tracks}
        before = len(pl["tracks"])
        pl["tracks"] = [t for t in pl["tracks"]
                        if id(t) not in drop and (int(t["i"]), int(t["d"])) not in keys]
        n = before - len(pl["tracks"])
        if n:
            self._liked_cache = None
            self._lib_save()
        return n

    # ---- dialogs --------------------------------------------------------

    def _unavail_dialog(self, title, message, on_clear=None, on_ignore=None, on_rescan=None, on_all=None):
        frag = get_last_fragment()
        act = frag.getParentActivity() if frag is not None else None
        act = getattr(getattr(self, "_editor", None), "act", None) or act
        if act is None:
            return

        def build_tg(a):
            b = _jc("org.telegram.ui.ActionBar.AlertDialog$Builder")(a)
            click = _proxy("org.telegram.ui.ActionBar.AlertDialog$OnButtonClickListener", "onClick")
            b.setTitle(title)
            b.setMessage(message)
            if on_clear is not None:
                b.setPositiveButton(strings("unavail_clear"), click(lambda d, w: on_clear()))
            if on_all is not None and on_rescan is not None:
                # four actions, three slots: Downloaded Songs drops Ignore (its auto-clean makes it moot)
                b.setNegativeButton(on_all[0], click(lambda d, w: on_all[1]()))
                b.setNeutralButton(strings("unavail_rescan"), click(lambda d, w: on_rescan()))
                return b.create()
            b.setNegativeButton(strings("unavail_ignore") if on_clear is not None else strings("unavail_ok"),
                                click(lambda d, w: on_ignore() if on_ignore is not None else None))
            if on_all is not None:
                b.setNeutralButton(on_all[0], click(lambda d, w: on_all[1]()))
            elif on_rescan is not None:
                b.setNeutralButton(strings("unavail_rescan"), click(lambda d, w: on_rescan()))
            return b.create()

        def build_android(a):
            b = jclass("android.app.AlertDialog$Builder")(a)
            click = _proxy("android.content.DialogInterface$OnClickListener", "onClick")
            b.setTitle(title)
            b.setMessage(message)
            if on_clear is not None:
                b.setPositiveButton(strings("unavail_clear"), click(lambda d, w: on_clear()))
            if on_all is not None and on_rescan is not None:
                # four actions, three slots: Downloaded Songs drops Ignore (its auto-clean makes it moot)
                b.setNegativeButton(on_all[0], click(lambda d, w: on_all[1]()))
                b.setNeutralButton(strings("unavail_rescan"), click(lambda d, w: on_rescan()))
                return b.create()
            b.setNegativeButton(strings("unavail_ignore") if on_clear is not None else strings("unavail_ok"),
                                click(lambda d, w: on_ignore() if on_ignore is not None else None))
            if on_all is not None:
                b.setNeutralButton(on_all[0], click(lambda d, w: on_all[1]()))
            elif on_rescan is not None:
                b.setNeutralButton(strings("unavail_rescan"), click(lambda d, w: on_rescan()))
            return b.create()

        def show():
            for build in (build_tg, build_android):
                try:
                    build(act).show()
                    return
                except Exception:
                    continue
        try:
            run_on_ui_thread(show)
        except Exception:
            show()

    def _unavail_all(self, pid):
        """Every track in playlist `pid` that can't be played right now (unloadable or flagged unavailable)."""
        out = []
        with tolerated():
            pl = self._lib_pl(pid)
            ed = getattr(self, "_editor", None)
            if pl is None or ed is None:
                return out
            tracks = list(pl["tracks"])
            msgs = ed._lib_known(tracks)
            for t, m in zip(tracks, msgs):
                if m is None:
                    if self._resolver.state((int(t["i"]), int(t["d"]))) == "gone":
                        out.append(t)
                elif self._unavailable(m):
                    out.append(t)
        return out

    def _unavail_queue_items(self, ed):
        """Unplayable tracks in the current queue (never the one that is playing)."""
        out = []
        with tolerated():
            for m in list(ed.items):
                if ed._key(m) != ed.playing_key and self._unavailable(m):
                    out.append(m)
        return out

    def _unavail_queue_remove(self, ed, items):
        mc = self._get_mc()
        pl = self._get_playlist(mc) if mc is not None else None
        if pl is None or not items:
            return 0
        n = 0
        for m in items:
            with tolerated():
                if self._playlist_remove_by_id(mc, pl, m.getId(), m.getDialogId()):
                    n += 1
        with tolerated():
            self._resync_current(mc, pl)
        with tolerated():
            ed._reload()
        return n

    def _unavail_track_dialog(self, t, m, pid, after=None, queue=None):
        """Tapping an unavailable row: what happened, whether it can be fixed, Clear / Ignore."""
        info = self._unavail_info(t, m)
        kind_title, cause, fix = self._unavail_text(info)
        name = str((t or {}).get("t") or strings("audio"))
        msg = strings("unavail_track_msg", name, cause, fix)

        def clear():
            if pid:
                self._unavail_clear(pid, [t])
                self._bulletin(strings("removed_the_unavailable_track"))
            if after is not None:
                after()

        def rescan():
            def done(n):
                self._dl_deeped = True
                self._bulletin(strings("couldnt_read_telegrams_storage_index") if n < 0 else
                               strings("added_n_downloaded_tracks", n) if n else
                               strings("no_new_downloaded_tracks_found"), error=n < 0)
                if after is not None:
                    after()
            self._bulletin(strings("searching_for_downloaded_songs"))
            self._dl_scan(lambda: self._dl_deep(done))

        def ignore():
            if pid:
                self._unavail_ignore([t])
            if after is not None:
                after()
        def remove_all():
            if queue is not None:
                n = self._unavail_queue_remove(queue, self._unavail_queue_items(queue))
            else:
                n = self._unavail_clear(pid, self._unavail_all(pid))
            self._bulletin(strings("cleared_n_tracks", n))
            if after is not None:
                after()

        def clear_queue_one():
            with tolerated():
                queue._remove(m)
        if queue is not None:
            every = self._unavail_queue_items(queue)
            if m is not None and queue._key(m) == queue.playing_key:
                every = [x for x in every if queue._key(x) != queue.playing_key]
        else:
            every = self._unavail_all(pid) if pid else []
        can_clear = bool(pid) or (queue is not None and m is not None and queue._key(m) != queue.playing_key)
        self._unavail_dialog(kind_title, msg,
                             (clear if pid else clear_queue_one) if can_clear else None, ignore,
                             rescan if pid == "downloaded" else None,
                             (strings("unavail_remove_all", len(every)), remove_all) if len(every) > 1 else None)

    def _unavail_close_prompt(self, pid, tracks):
        """Leaving a playlist that holds unavailable tracks: ask before anything is deleted."""
        tracks = [t for t in tracks if not self._unavail_is_ignored(t)]
        if not tracks:
            return
        counts = {"gone": 0, "access": 0}
        why_seen = {}
        for t in tracks:
            info = self._unavail_info(t, None)
            counts[info["kind"]] += 1
            why_seen.setdefault(info["kind"], info["why"])
        parts = []
        for kind in ("gone", "access"):
            if counts[kind]:
                parts.append(strings("unavail_close_part", counts[kind], strings("unavail_short_" + kind),
                                     strings("unavail_cause_" + why_seen[kind]),
                                     strings("unavail_fix_" + why_seen[kind])))
        msg = "\n\n".join(parts) + "\n\n" + strings("unavail_close_hint")
        snap = list(tracks)

        def clear():
            n = self._unavail_clear(pid, snap)
            if n:
                self._bulletin(strings("cleared_n_tracks", n))
            with tolerated():
                ed = getattr(self, "_editor", None)
                if ed is not None and ed.dialog.isShowing():
                    ed._lib_render()

        def ignore():
            self._unavail_ignore(snap)
        self._unavail_dialog(strings("unavail_close_title", len(tracks)), msg, clear, ignore)

    # ---- early account rebind ------------------------------------------

    def _lib_rebind_all(self, force=False):
        """Move every chat saved under a logged-out account to one that can open it, up front,
        so the library is ready when it's opened instead of re-binding on first tap."""
        now = time.monotonic()
        if not force and now - self.__dict__.get("_rebind_all_t", -99.0) < _SWEEP_GAP:
            return
        self._rebind_all_t = now

        def sweep():
            with tolerated():
                chats = list(self._lib_data()["chats"])
                saved = False
                for c in chats:
                    with tolerated():
                        if int(c["d"]) >= 0:
                            continue
                        if self._acc_live(c.get("a", 0) or 0):
                            if not c.get("u"):
                                u = self._chat_username(c.get("a", 0), int(c["d"]))
                                if u:
                                    c["u"], saved = u, True
                        else:
                            self._lib_rebind(c)
                for f in list(self._lib_data()["friends"]):
                    with tolerated():
                        fa = int(f.get("a", 0) or 0)
                        if isinstance(f, dict) and not f.get("u") and self._acc_live(fa):
                            u = self._user_username(fa, int(f.get("d", f.get("id", 0)) or 0))
                            if u:
                                f["u"], saved = u, True
                if saved:
                    self._lib_save()
        try:
            run_on_ui_thread(sweep)
        except Exception:
            sweep()

    def _lib_rebind_boot(self):
        """Plugin load: sweep once the accounts are up, again after dialogs have loaded."""
        for ms in (3000, 15000):
            with tolerated():
                self._post(lambda: self._lib_rebind_all(True), ms)
