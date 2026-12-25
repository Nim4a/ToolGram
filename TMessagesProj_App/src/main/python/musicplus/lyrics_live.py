import json
import threading
from .compat import run_on_ui_thread
from .lyrics import _lyr_fetch, _lyr_word_ends
from .lyrics_embedded import read as _emb_read
from .safe import tolerated

MISS = object()
_MAX = 30


def key_of(m):
    try:
        return (int(m.getId()), int(m.getDialogId()))
    except Exception:
        return None


MODES = ("off", "tab", "auto")


def mini_mode(p):
    """Lyrics in Player Bar: off | tab (only after leaving the lyrics tab) | auto (after leaving lyrics anywhere)."""
    try:
        v = p.get_setting("lyrics_mini_mode", None)
        if v == "always":  # replaced by Automatic
            return "auto"
        if v in MODES:
            return v
        return "auto" if p.get_setting("lyrics_mini_line", True) else "off"
    except Exception:
        return "auto"


def store(p):
    return p.__dict__.setdefault("_lyr_store", {})


def pref(p, key):
    try:
        d = json.loads(p.get_setting("lyrics_prefs_v1", "") or "{}")
        return d.get("%d:%d" % tuple(key), {}) if isinstance(d, dict) else {}
    except Exception:
        return {}


def build_state(key, data, off=0, cont=False):
    pass
    ts, tx, ws, we = [], [], [], []
    for l in data["lines"]:
        ts.append(int(l["t"]))
        tx.append(l["text"] or "")
        w = l.get("w")
        ends = None
        if w:
            with tolerated():
                ends = _lyr_word_ends(l)
        if w and ends:
            ws.append([int(x[0]) for x in w])
            we.append(list(ends))
        else:
            ws.append(None)
            we.append(None)
    if not ts:
        return None
    return {"key": key, "ts": ts, "tx": tx, "ws": ws, "we": we, "off": int(off), "cont": cont}


def preload(p, m):
    pass
    key = key_of(m)
    if key is None:
        return
    st = store(p)
    busy = p.__dict__.setdefault("_lyr_busy", set())
    if key in st or key in busy:
        return
    from .editor import _QueueEditor
    pf = pref(p, key)
    q = pf.get("q")
    if isinstance(q, (list, tuple)) and len(q) == 2 and str(q[0]).strip():
        title, artist = str(q[0]), str(q[1] or "")
    else:
        title, artist = _QueueEditor._title_of(m), _QueueEditor._author_of(m)
    prefer = pf.get("src")
    try:
        dur = int(m.getDuration())
    except Exception:
        dur = 0
    path = None
    with tolerated():
        f = p._emb_file(m)
        path = str(f.getAbsolutePath()) if f is not None else None
    online = p._net_ok()
    busy.add(key)

    def work():
        emb = None
        try:
            emb = _emb_read(path) if path else None
            if emb is not None:
                emb.setdefault("id", "local")
            res = _lyr_fetch(title, artist, "", dur, emb, online, None, prefer)
        except Exception:
            res = emb

        def done():
            busy.discard(key)
            if res or online:
                st[key] = res
                while len(st) > _MAX:
                    st.pop(next(iter(st)), None)
        run_on_ui_thread(done)
    threading.Thread(target=work, daemon=True, name="MusicPlus-lyr-pre").start()
