"""Debug layer: counts suspicious repeats and shows the copyable blue screen (crashlog) when one runs away."""
import time

from . import crashlog
from .safe import tolerated

_HITS = {}
_LAST_SHOWN = [0.0]


def note(msg):
    """A line in the trail every blue screen carries."""
    with tolerated():
        crashlog.crumb(msg)


def hit(name, window=8.0, limit=6, info=None):
    """Count an event. When it happens `limit` times inside `window` seconds, show the blue screen (max one per 30 s)."""
    now = time.monotonic()
    q = [t for t in _HITS.get(name, ()) if now - t < window]
    q.append(now)
    _HITS[name] = q
    if len(q) < limit or now - _LAST_SHOWN[0] < 30.0:
        return
    _LAST_SHOWN[0] = now
    _HITS[name] = []
    body = "'%s' fired %d times in %.0f s (this is what keeps refreshing / flashing)\n" % (name, len(q), now - q[0])
    with tolerated():
        body += str(info() if callable(info) else (info or ""))
    report("Debug: " + name, body)


def report(title, text):
    """Blue screen with Copy. Never raises."""
    with tolerated():
        crashlog.show_log(title, text)


def fragment_chain():
    """Which Telegram screens are open (the last one is the visible one)."""
    out = []
    with tolerated():
        from .compat import get_last_fragment
        f = get_last_fragment()
        if f is not None:
            out.append("last fragment: " + str(f.getClass().getName()))
            for name in ("searching", "searchWas", "isSearching"):
                with tolerated():
                    out.append("  %s=%s" % (name, getattr(f, name)))
    return "\n".join(out)
