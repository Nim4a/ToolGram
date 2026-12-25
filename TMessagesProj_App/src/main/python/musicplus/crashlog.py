import os
import re
import threading
import time
import traceback
from collections import deque

from .compat import dynamic_proxy, find_class, jclass, run_on_ui_thread
from .meta import _PLUGIN_VERSION
from .safe import tolerated
from . import fsio

_TRAIL = deque(maxlen=24)
_STATE = {"dir": None, "alive": False, "handler": None, "prev": None, "plugin": None}
_PREFIX = re.compile(r"^\S+\s+\S+\s+\d+\s+\d+\s+\w\s+[^:]*:\s?")


def _dir():
    if _STATE["dir"] is None:
        ctx = find_class("org.telegram.messenger.ApplicationLoader").applicationContext
        d = os.path.join(str(ctx.getFilesDir().getAbsolutePath()), "musicplus_crash")
        os.makedirs(d, exist_ok=True)
        _STATE["dir"] = d
    return _STATE["dir"]


def _write(name, text):
    fsio.write_text(os.path.join(_dir(), name), text)


def _read(name):
    try:
        return fsio.read_text(os.path.join(_dir(), name))
    except Exception:
        return ""


def _rm(name):
    with tolerated():
        fsio.remove(os.path.join(_dir(), name))


def crumb(msg):
    _TRAIL.append(time.strftime("%H:%M:%S ") + str(msg)[:200])


def arm(stage):
    crumb("ARM " + stage)
    with tolerated():
        _write("pending.txt", stage)


def disarm(stage=""):
    _rm("pending.txt")
    crumb("DISARM " + stage)


def _device():
    out = ""
    with tolerated():
        B, V = jclass("android.os.Build"), jclass("android.os.Build$VERSION")
        out = f"{B.MODEL} · Android {V.RELEASE} (API {V.SDK_INT})"
    with tolerated():
        out += f" · TG {find_class('org.telegram.messenger.BuildVars').BUILD_VERSION_STRING}"
    return out


def short_trace(text, frames=10, tail=6):
    """Dedupe repeated frames; per stack keep the top frames and the last callers (where it started)."""
    items, last, rep = [], None, 0
    for ln in str(text).replace("\r", "").split("\n"):
        ln = _PREFIX.sub("", ln).rstrip()
        if not ln:
            continue
        if ln == last:
            rep += 1
            continue
        if rep:
            items.append(f"  (x{rep + 1})")
            rep = 0
        last = ln
        items.append(ln)
    if rep:
        items.append(f"  (x{rep + 1})")
    out, run = [], []

    def flush():
        ats = [k for k, x in enumerate(run) if x.lstrip().startswith("at ")]
        if len(ats) > frames + tail:
            lo, hi = ats[frames], ats[-tail]
            run[lo:hi] = [f"  \u2026 {len(ats) - frames - tail} frames hidden \u2026"]
        out.extend(run)
        run.clear()
    for x in items:
        if x.lstrip().startswith("at ") or x.startswith("  (x") or x.startswith("  \u2026"):
            run.append(x)
        else:
            flush()
            out.append(x)
    flush()
    return "\n".join(out)


def _heap_line():
    with tolerated():
        rt = jclass("java.lang.Runtime").getRuntime()
        used = (int(rt.totalMemory()) - int(rt.freeMemory())) >> 20
        p = _STATE["plugin"]
        n = len(p._msg_cache) if p is not None else -1
        return "heap %d/%dMB \u00b7 cached msgs=%d \u00b7 threads=%d" % (
            used, int(rt.maxMemory()) >> 20, n, threading.active_count())
    return ""


def compose(kind, trace="", pending=""):
    lines = [f"Music + {_PLUGIN_VERSION} · {time.strftime('%Y-%m-%d %H:%M')}", _device(), kind]
    if "OutOfMemory" in str(trace):
        h = _heap_line()
        if h:
            lines.append(h)
    if pending:
        lines.append("was running: " + pending)
    if trace:
        lines += ["", short_trace(trace)]
    if _TRAIL:
        lines += ["", "last steps:", *list(_TRAIL)[-10:]]
    return "\n".join(lines)


_EXIT_REASONS = {2: "SIGNALED", 3: "LOW_MEMORY", 4: "CRASH", 5: "CRASH_NATIVE", 6: "ANR", 7: "INIT_FAILURE",
                 8: "PERMISSION_CHANGE", 9: "EXCESSIVE_RESOURCES", 12: "DEPENDENCY_DIED", 13: "OTHER", 14: "FREEZER"}


def _exit_tail():
    with tolerated():
        if int(jclass("android.os.Build$VERSION").SDK_INT) < 30:
            return ""
        ctx = find_class("org.telegram.messenger.ApplicationLoader").applicationContext
        am = ctx.getSystemService("activity")
        infos = am.getHistoricalProcessExitReasons(str(ctx.getPackageName()), 0, 6)
        out = []
        for k in range(int(infos.size())):
            e = infos.get(k)
            reason = int(e.getReason())
            if reason not in _EXIT_REASONS:
                continue
            when = time.strftime("%m-%d %H:%M:%S", time.localtime(int(e.getTimestamp()) / 1000.0))
            out.append("%s %s (status %s) %s\n  %s" % (when, _EXIT_REASONS[reason], int(e.getStatus()),
                                                      str(e.getProcessName()), str(e.getDescription() or "")))
            if len(out) >= 2:
                break
        return "\n".join(out)[:1500]
    return ""


def _enabled():
    try:
        return bool(_STATE["plugin"].get_setting("show_crash_reports", False))
    except Exception:
        return False


def install(plugin=None):
    _STATE["alive"] = True
    _STATE["plugin"] = plugin
    with tolerated():
        T = jclass("java.lang.Thread")
        prev = T.getDefaultUncaughtExceptionHandler()

        class _Handler(dynamic_proxy(jclass("java.lang.Thread$UncaughtExceptionHandler"))):
            def __init__(self, nxt):
                super().__init__()
                self.nxt = nxt

            def uncaughtException(self, thread, ex):
                with tolerated():
                    if _STATE["alive"]:
                        tr = str(jclass("android.util.Log").getStackTraceString(ex))
                        _write("crash.txt", compose("Crash on thread " + str(thread.getName()), trace=tr))
                if self.nxt is not None:
                    self.nxt.uncaughtException(thread, ex)

        h = _Handler(prev)
        _STATE["handler"], _STATE["prev"] = h, prev
        T.setDefaultUncaughtExceptionHandler(h)
    with tolerated():
        _check_previous_run()


def uninstall():
    _STATE["alive"] = False
    with tolerated():
        T = jclass("java.lang.Thread")
        if _STATE["handler"] is not None and T.getDefaultUncaughtExceptionHandler() == _STATE["handler"]:
            T.setDefaultUncaughtExceptionHandler(_STATE["prev"])


def _check_previous_run():
    crash, pending = _read("crash.txt"), _read("pending.txt").strip()
    body = crash
    if not body and pending:
        body = compose("The app died while running this (native crash or kill)", pending=pending)
        tail = _exit_tail()
        if tail:
            body += "\n\nprocess exit info:\n" + tail
    _rm("crash.txt")
    _rm("pending.txt")
    if body and _enabled():
        _later(lambda: _show_now(body, "Music + crashed last time"), 2500)


def report(where, exc=None, kind="Error"):
    if not _enabled():
        return
    tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)) if exc is not None else ""
    body = compose(f"{kind}: {where}", trace=tb)
    _later(lambda: _show_now(body, where), 100)


def show_log(title, log_text):
    body = compose(title) + "\n\n" + str(log_text)
    _later(lambda: _show_now(body, title), 100)


def _later(fn, ms):
    def go():
        with tolerated():
            run_on_ui_thread(fn)
    t = threading.Timer(ms / 1000.0, go)
    t.daemon = True
    t.start()


def _activity():
    with tolerated():
        from .compat import get_last_fragment
        f = get_last_fragment()
        return f.getParentActivity() if f is not None else None
    return None


def _preview(full):
    """A short, readable summary: what happened plus the first few trace lines."""
    lines = str(full).split("\n")
    try:
        cut = lines.index("", 2)
    except ValueError:
        cut = len(lines)
    head = lines[2:cut]
    rest, k = [], cut + 1
    while k < len(lines) and lines[k] != "":
        rest.append(lines[k])
        k += 1
    out = (head[:2] + rest[:4]) or lines[:5]
    out = [ln if len(ln) <= 90 else ln[:87] + "\u2026" for ln in out]
    return "\n".join(out), len(lines)


def _show_now(full, title):
    act = _activity()
    if act is None:
        _later(lambda: _show_now(full, title), 1500)
        return
    from .android import _proxies
    Click = _proxies()[1]
    LL = jclass("android.widget.LinearLayout")
    TV = jclass("android.widget.TextView")
    GD = jclass("android.graphics.drawable.GradientDrawable")
    LP = jclass("android.widget.LinearLayout$LayoutParams")
    TF = jclass("android.graphics.Typeface")
    dm = act.getResources().getDisplayMetrics()
    d = float(dm.density)

    def dp(v):
        return int(round(v * d))

    def color(a, r, g, b):
        v = (a << 24) | (r << 16) | (g << 8) | b
        return v - (1 << 32) if v & 0x80000000 else v

    WHITE, BLUE = color(255, 255, 255, 255), color(255, 0, 90, 158)
    dlg = jclass("android.app.Dialog")(act)
    dlg.requestWindowFeature(1)
    card = LL(act)
    card.setOrientation(1)
    card.setPadding(dp(22), dp(22), dp(22), dp(18))
    bg = GD()
    bg.setColor(BLUE)
    bg.setCornerRadius(float(dp(24)))
    card.setBackground(bg)

    def text(s, size, bold=False, mono=False, alpha=255):
        t = TV(act)
        t.setText(str(s))
        t.setTextSize(float(size))
        t.setTextColor(color(alpha, 255, 255, 255))
        if bold:
            t.setTypeface(TF.DEFAULT_BOLD)
        if mono:
            t.setTypeface(TF.MONOSPACE)
        return t

    card.addView(text(":(", 40), LP(-2, -2))
    tt = text("Music + ran into a problem", 19, bold=True)
    tt.setPadding(0, dp(6), 0, 0)
    card.addView(tt, LP(-1, -2))
    st = text("This comes from the Music + plugin, not from Telegram. Your account and chats are fine.", 13, alpha=225)
    st.setPadding(0, dp(6), 0, dp(12))
    card.addView(st, LP(-1, -2))

    short, total = _preview(full)
    box = LL(act)
    box.setOrientation(1)
    box.setPadding(dp(12), dp(10), dp(12), dp(10))
    bb = GD()
    bb.setColor(color(50, 0, 0, 0))
    bb.setCornerRadius(float(dp(12)))
    box.setBackground(bb)
    log = text(short, 11, mono=True, alpha=235)
    log.setMaxLines(8)
    log.setEllipsize(jclass("android.text.TextUtils$TruncateAt").END)
    box.addView(log, LP(-1, -2))
    card.addView(box, LP(-1, -2))
    more = text("Short preview of %d lines. Copy or send the full report to @AJ_Plugins." % total, 11, alpha=190)
    more.setPadding(dp(2), dp(8), 0, dp(14))
    card.addView(more, LP(-1, -2))
    row = LL(act)
    row.setOrientation(0)

    def toast(s):
        with tolerated():
            jclass("android.widget.Toast").makeText(act, str(s), 0).show()

    def copy(_v):
        cm = act.getSystemService("clipboard")
        cm.setPrimaryClip(jclass("android.content.ClipData").newPlainText("Music + log", full))
        toast("Full report copied")

    def saved(_v):
        def work():
            ok, err = False, "plugin not ready"
            with tolerated():
                from .helpers import _PLUGIN_REF
                p = _PLUGIN_REF.get("plugin")
                ctx = find_class("org.telegram.messenger.ApplicationLoader").applicationContext
                base = ctx.getExternalCacheDir() or ctx.getCacheDir()
                path = os.path.join(str(base.getAbsolutePath()), f"MusicPlus-log-{time.strftime('%Y%m%d-%H%M%S')}.txt")
                fsio.write_text(path, full)
                ok, err = p._xfer_send_saved(path, "Music + crash log")
            _later(lambda: toast("Sent to Saved Messages" if ok else "Couldn't send: " + str(err)), 10)
        threading.Thread(target=work, daemon=True).start()

    def button(label, fn, first=False, primary=False):
        b = TV(act)
        b.setText(label)
        b.setTextSize(13.0)
        b.setSingleLine(True)
        b.setTypeface(TF.DEFAULT_BOLD)
        b.setTextColor(BLUE if primary else WHITE)
        b.setGravity(17)
        b.setPadding(dp(6), dp(12), dp(6), dp(12))
        g = GD()
        g.setColor(WHITE if primary else color(60, 255, 255, 255))
        g.setCornerRadius(float(dp(14)))
        b.setBackground(g)
        b.setOnClickListener(Click(fn))
        lp = LP(0, -2, 1.0)
        if not first:
            lp.setMargins(dp(8), 0, 0, 0)
        row.addView(b, lp)

    button("Copy", copy, True)
    button("Saved Messages", saved, primary=True)
    button("Close", lambda _v: dlg.dismiss())
    card.addView(row, LP(-1, -2))
    dlg.setContentView(card)
    dlg.setCanceledOnTouchOutside(False)
    dlg.setCancelable(True)
    with tolerated():
        w = dlg.getWindow()
        w.setBackgroundDrawable(jclass("android.graphics.drawable.ColorDrawable")(0))
        w.setLayout(min(dp(380), int(dm.widthPixels) - dp(32)), -2)
        w.addFlags(2)
        w.setDimAmount(0.6)
    dlg.show()
