pass
from .compat import find_class, get_private_field
from .safe import tolerated


def install(p, add):
    def before(param):
        with tolerated():
            if getattr(p, "_adv_busy", False):
                return
            by_stop = bool(param.args[0]) if param.args else False
            mc = p._get_mc()
            if mc is None:
                return
            sc = find_class("org.telegram.messenger.SharedConfig")
            rep = int(getattr(sc, "repeatMode", 0))
            if by_stop and rep == 2:
                return
            pm = mc.getPlayingMessageObject()
            if pm is None or not bool(pm.isMusic()):
                return
            shuffle, rev = p._read_order()
            lst = get_private_field(mc, "shuffledPlaylist" if shuffle else "playlist")
            if lst is None or int(lst.size()) < 2:
                return
            n = int(lst.size())
            i = p._index_of(lst, int(pm.getId()), int(pm.getDialogId()))
            if i < 0:
                i = p._current_index(mc)
            if not 0 <= i < n:
                return
            j = i + (1 if rev else -1)
            if not 0 <= j < n:
                loop = False
                with tolerated():
                    loop = bool(get_private_field(mc, "forceLoopCurrentPlaylist"))
                if by_stop and rep == 0 and not loop:
                    return
                j = 0 if j >= n else n - 1
            nxt = lst.get(j)
            if nxt is None or not bool(nxt.isMusic()):
                return
            with tolerated():
                nxt.audioProgress = 0.0
                nxt.audioProgressSec = 0
            p._set_int_field(mc, "currentPlaylistNum", j)
            p._adv_busy = True
            prev_remote = bool(getattr(p, "_allow_remote", False))
            p._allow_remote = True
            try:
                mc.playMessage(nxt)
            finally:
                p._adv_busy = False
                p._allow_remote = prev_remote
            param.setResult(True)
    add("playNextMessageWithoutOrder", before)
