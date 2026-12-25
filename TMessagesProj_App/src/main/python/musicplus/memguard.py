pass
import collections
import gc
import threading
import time

from .compat import find_class, jclass, run_on_ui_thread
from .safe import tolerated

_ST = {"on": False, "crumb": 0.0, "trim": 0.0, "gc": 0.0, "lvl": 0, "snap": None, "play": 0.0, "soon": False}
SETTLE_S = 4.0  # after a track starts: no gc.collect / cache trim until the player, cover and lyrics work is done

KEPT_EDITOR_IDLE_S = 600
LVL1, LVL2, LVL3 = 0.78, 0.86, 0.93


def _heap():
    rt = jclass("java.lang.Runtime").getRuntime()
    mx = int(rt.maxMemory())
    return (int(rt.totalMemory()) - int(rt.freeMemory())), mx


def _release_idle(p):
    pass
    kept = getattr(p, "_kept_editor", None)
    if kept is None:
        return
    if time.monotonic() - float(getattr(p, "_kept_t", 0.0) or 0.0) > KEPT_EDITOR_IDLE_S:
        p._kept_editor = None


def _growth_report(p):
    # Lightweight: uses gc counters only (no heap-wide object enumeration).
    c0, c1, c2 = gc.get_count()
    return c0 + c1 + c2, 0, "gc=%d/%d/%d" % (c0, c1, c2)


def note_play(p):
    """Called after every playMessage. It used to run the full check right here, on the UI thread, so the first
    track picked after a while paid for gc.collect() and a cache trim (ImageLoader.clearMemory + Runtime.gc) in the
    middle of its own start-up. Now only the time is noted; one coalesced check runs once things have settled."""
    _ST["play"] = time.monotonic()
    if _ST["soon"]:
        return
    _ST["soon"] = True

    def later():
        _ST["soon"] = False
        check(p)
    with tolerated():
        run_on_ui_thread(later, int(SETTLE_S * 1000) + 500)


def check(p):
    with tolerated():
        if time.monotonic() - _ST["play"] < SETTLE_S:
            return  # a track just started: the next note_play / the periodic loop checks again
        now = time.time()
        _release_idle(p)
        used, mx = _heap()
        frac = used / float(mx)
        if frac > 0.75 and now - _ST["gc"] > 120:
            _ST["gc"] = now
            gc.collect()
            used, mx = _heap()
            frac = used / float(mx)
        if frac > 0.45 and now - _ST["crumb"] > 300:
            _ST["crumb"] = now
            with tolerated():
                from . import crashlog
                n, live, top = _growth_report(p)
                crashlog.crumb("heap %d/%dMB msgs=%d thr=%d pyobj=%d editors=%d top=%s" % (
                    used >> 20, mx >> 20, len(p._msg_cache), threading.active_count(), n, live, top))
        lvl = 3 if frac > LVL3 else 2 if frac > LVL2 else 1 if frac > LVL1 else 0
        if lvl and now - _ST["trim"] > (10 if lvl >= 2 else 30):
            _ST["trim"] = now
            run_on_ui_thread(lambda: trim(p, lvl))


def start(p):
    if _ST["on"]:
        return
    _ST["on"] = True
    def loop():
        while _ST["on"]:
            time.sleep(20)
            check(p)
    threading.Thread(target=loop, daemon=True, name="smq-memguard").start()


def stop():
    _ST["on"] = False


def trim(p, lvl=1):
    with tolerated():
        from . import perfmon
        perfmon.event("memguard trim level %d" % lvl)
    with tolerated():
        for e in (getattr(p, "_editor", None), getattr(p, "_kept_editor", None)):
            if e is not None:
                for k in ("_lib_cvc", "_lib_cvu", "lyr_cache", "row_meta_cache", "dl_cache", "_av_bmps"):
                    with tolerated():
                        e.__dict__.get(k, {}).clear()
        p._kept_editor = None
    with tolerated():
        p._mini_rows._prune(force=True)
    with tolerated():
        from .editor import lyrics_full as _lf
        _lf._SHOWN.clear()
    with tolerated():
        p._friend_track_cache.clear()
    with tolerated():
        p.__dict__.pop("_cover_big", None)
    keep = 400 if lvl <= 1 else 120 if lvl == 2 else 40
    with tolerated():
        mi = p._msg_cache
        with mi._rl:
            while len(mi) > keep:
                mi.popitem(last=False)
    if lvl >= 3:
        with tolerated():
            find_class("org.telegram.messenger.ImageLoader").getInstance().clearMemory()
        with tolerated():
            ed = getattr(p, "_editor", None)
            if ed is not None:
                ed.lib_covers = [c for c in ed.lib_covers[-60:]]
    gc.collect()
    with tolerated():
        from . import crashlog
        used, mx = _heap()
        ed = getattr(p, "_editor", None)
        crashlog.crumb("memory high L%d: caches trimmed, heap now %d/%dMB, covers=%s avatars=%s" % (
            lvl, used >> 20, mx >> 20, len(getattr(ed, "lib_covers", []) or []) if ed is not None else "-",
            len(ed.__dict__.get("_av_bmps", {})) if ed is not None else "-"))
