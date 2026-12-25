import time

from .compat import find_class, jclass
from .safe import tolerated

removed = set()

_EMPTY_MEDIA = ("TL_messageMediaEmpty", "TL_messageMediaUnsupported")


def _name(o):
    try:
        return str(o.getClass().getSimpleName())
    except Exception:
        return ""


def key_of(m):
    try:
        return (int(m.getId()), int(m.getDialogId()))
    except Exception:
        return None


def restricted_reason(reasons):
    try:
        for r in list(reasons or ()):
            if str(r.platform) in ("all", "android") and str(r.reason) != "sensitive":
                return True
    except Exception:
        pass
    return False


_acc = {}
_ACC_TTL = 20.0


def _public(chat):
    with tolerated():
        if str(getattr(chat, "username", "") or "").strip():
            return True
    with tolerated():
        for u in list(getattr(chat, "usernames", None) or ()):
            if bool(getattr(u, "active", True)) and str(getattr(u, "username", "") or "").strip():
                return True
    return False


def lost_access(chat):
    """True when this chat can no longer serve files: banned/forbidden, or left a private chat."""
    if chat is None:
        return False
    if "Forbidden" in _name(chat) or bool(getattr(chat, "kicked", False)):
        return True
    return bool(getattr(chat, "left", False)) and not _public(chat)


def inaccessible(m):
    """The track's account is logged out, or its chat was left / banned (private). Nothing can fetch it."""
    try:
        acc, did = int(m.currentAccount), int(m.getDialogId())
    except Exception:
        return False
    key = (acc, did)
    now = time.monotonic()
    c = _acc.get(key)
    if c is not None and now - c[0] < _ACC_TTL:
        return c[1]
    res = False
    with tolerated():
        if not bool(find_class("org.telegram.messenger.UserConfig").getInstance(acc).isClientActivated()):
            res = True
    if not res and did < 0:
        with tolerated():
            chat = find_class("org.telegram.messenger.MessagesController").getInstance(acc).getChat(-did)
            res = lost_access(chat)
    _acc[key] = (now, res)
    return res


def gone(m):
    if m is None:
        return False
    k = key_of(m)
    if k is not None and k in removed:
        return True
    with tolerated():
        if bool(getattr(m, "isRestrictedMessage", False)):
            return True
    with tolerated():
        if restricted_reason(getattr(m.messageOwner, "restriction_reason", None)):
            return True
    with tolerated():
        media = m.messageOwner.media
        if media is not None and _name(media) in _EMPTY_MEDIA:
            return True
    doc = None
    with tolerated():
        doc = m.getDocument()
    if doc is None:
        return True
    if _name(doc).lower().endswith("documentempty"):
        return True
    return inaccessible(m)


def has_local_copy(m):
    want = 0
    with tolerated():
        doc = m.getDocument()
        want = int(doc.size) if doc is not None else 0

    def complete(f):
        try:
            if f is None or not bool(f.exists()):
                return False
            n = int(f.length())
            return n > 0 and (want <= 0 or n >= want)
        except Exception:
            return False
    with tolerated():
        FL = find_class("org.telegram.messenger.FileLoader")
        if complete(FL.getInstance(int(m.currentAccount)).getPathToMessage(m.messageOwner)):
            return True
    with tolerated():
        path = m.messageOwner.attachPath
        if path and str(path).strip() and complete(jclass("java.io.File")(str(path))):
            return True
    return False


def unavailable(m):
    return m is not None and gone(m) and not has_local_copy(m)
