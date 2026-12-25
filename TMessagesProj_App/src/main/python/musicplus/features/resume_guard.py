import time

from ..compat import MethodHook, find_class, get_private_field, jclass, run_on_ui_thread
from ..safe import tolerated
from .. import crashlog as _crashlog

_VIEWER = "org.telegram.ui.PhotoViewer"


_SYSTEM_PAUSE_FRAMES = ("onAudioFocusChange", "didReceivedNotification")


class _PluginResumeGuard:
    pass

    def _install_resume_guard(self):
        MC = find_class("org.telegram.messenger.MediaController")
        PV = find_class(_VIEWER)
        if MC is None or PV is None:
            return
        plugin = self
        self._rg = {"open": False, "snap": None}

        class OpenHook(MethodHook):
            def before_hooked_method(self, param):
                with tolerated():
                    plugin._rg_on_open()

        class CloseHook(MethodHook):
            def before_hooked_method(self, param):
                with tolerated():
                    plugin._rg["open"] = False

        class PauseHook(MethodHook):
            def before_hooked_method(self, param):
                with tolerated():
                    plugin._rg_on_pause()

        class ResumeHook(MethodHook):
            def before_hooked_method(self, param):
                with tolerated():
                    if plugin._rg_on_resume():
                        return
                    param.setResult(None)

        class VoicePlayHook(MethodHook):
            def before_hooked_method(self, param):
                with tolerated():
                    plugin._vs_before_play(param)

            def after_hooked_method(self, param):
                with tolerated():
                    plugin._vs_after_play(param)

        class VoiceEndHook(MethodHook):
            def after_hooked_method(self, param):
                with tolerated():
                    plugin._vs_after_cleanup(param)

        self._vs = None
        for cls, name, hook in ((PV, "openPhoto", OpenHook()), (PV, "closePhoto", CloseHook()),
                                (MC, "pauseMessage", PauseHook()), (MC, "tryResumePausedAudio", ResumeHook()),
                                (MC, "playMessage", VoicePlayHook()), (MC, "cleanupPlayer", VoiceEndHook())):
            with tolerated():
                unhooks = self.hook_all_methods(cls, name, hook)
                if unhooks:
                    self._hooks.extend(unhooks if isinstance(unhooks, list) else [unhooks])



    def _rg_music_playing(self):
        pass
        mc = self._get_mc()
        if mc is None:
            return False, "no mc"
        pm = mc.getPlayingMessageObject()
        flag_paused = bool(mc.isMessagePaused())
        real = None
        with tolerated():
            player = get_private_field(mc, "audioPlayer")
            if player is not None:
                real = bool(player.isPlaying())
        playing = pm is not None and not flag_paused and real is not False
        return playing, "msg=%s flag_paused=%s player=%s" % (pm is not None, flag_paused, real)

    def _rg_on_open(self):
        rg = self._rg
        if rg["open"]:
            return
        rg["open"] = True
        playing, why = self._rg_music_playing()
        rg["snap"] = {"playing": playing, "user_paused": False}
        _crashlog.crumb("viewer open: music playing=%s (%s)" % (playing, why))

    def _rg_on_pause(self):
        rg = self._rg
        snap = rg["snap"]
        if not rg["open"] or snap is None or snap["user_paused"]:
            return
        for frame in jclass("java.lang.Throwable")().getStackTrace():
            if any(k in str(frame.getMethodName()) for k in _SYSTEM_PAUSE_FRAMES):
                return
        snap["user_paused"] = True
        _crashlog.crumb("viewer open: music paused by the user")

    def _rg_on_resume(self):
        pass
        if not self._from_media_viewer():
            return True
        snap = self._rg["snap"]
        self._rg["snap"] = None
        allow = bool(snap and snap["playing"] and not snap["user_paused"])
        _crashlog.crumb("viewer closed: resume %s (%s)" % ("allowed" if allow else "blocked", snap))
        return allow

    @staticmethod
    def _from_media_viewer():
        for frame in jclass("java.lang.Throwable")().getStackTrace():
            if str(frame.getClassName()).startswith(_VIEWER):
                return True
        return False

    # ---- voice / round video played over music: keep the queue and bring the music back afterwards ----
    # Telegram saves the music state when a voice starts and restores it (paused) when the voice ends. That restore
    # silently fails whenever the queue was reordered/shuffled by us, so we keep our own copy and redo it.

    def _vs_before_play(self, param):
        if not param.args or param.args[0] is None:
            return
        msg = param.args[0]
        mc = param.thisObject
        if bool(msg.isMusic()):
            vs = self._vs
            if vs is not None:
                if _stack_has("restoreMusicPlaylistState"):
                    vs["tg_restore"] = True
                elif not getattr(self, "_vs_busy", False):
                    self._vs = None
            return
        if self._vs is not None:
            return
        pm = mc.getPlayingMessageObject()
        if pm is None or not bool(pm.isMusic()):
            return
        pl = self._get_playlist(mc)
        key = self._msg_key(pm)
        if pl is None or int(pl.size()) == 0 or key is None:
            return
        paused = bool(mc.isMessagePaused())
        self._vs = {"msgs": [pl.get(i) for i in range(int(pl.size()))], "first": pm, "key": key,
                    "playing": not paused, "origin": self._origin_pack(), "tg_restore": False,
                    "pos": {"k": [int(key[0]), int(key[1])], "p": float(pm.audioProgress),
                            "ms": int(pm.audioProgressMs), "s": int(pm.audioProgressSec)}}
        _crashlog.crumb("voice over music: queue snapshot (playing=%s, n=%d)" % (not paused, len(self._vs["msgs"])))

    def _vs_after_play(self, param):
        vs = self._vs
        if vs is None or not vs.get("tg_restore") or not param.args or param.args[0] is None:
            return
        vs["tg_restore"] = False
        self._vs = None
        if not vs["playing"]:
            return
        mc = param.thisObject

        def go():
            with tolerated():
                pm = mc.getPlayingMessageObject()
                if pm is not None and bool(mc.isMessagePaused()) and self._msg_key(pm) == vs["key"]:
                    mc.playMessage(pm)
        run_on_ui_thread(go, 250)

    def _vs_after_cleanup(self, param):
        vs = self._vs
        if vs is None or len(param.args) < 2 or not bool(param.args[1]):
            return
        if self._called_from_mini_player():
            self._vs = None
            return
        mc = param.thisObject

        def go():
            with tolerated():
                cur = self._vs
                if cur is not vs:
                    return
                self._vs = None
                if mc.getPlayingMessageObject() is not None:
                    return
                self._vs_busy = True
                try:
                    self._vs_restore(mc, vs)
                finally:
                    self._vs_busy = False
        run_on_ui_thread(go, 250)

    def _vs_restore(self, mc, vs):
        first = vs["first"]
        src = vs.get("origin") or [None, None]
        self._origin_pin_until = time.monotonic() + 4.0
        self._rs_load_paused(mc, vs["msgs"], first, vs["pos"], None)
        self._rs_attach_saved_list(mc, src, vs["msgs"], int(first.currentAccount))
        with tolerated():
            self._origin_set(src[0], src[1], cover=None, owned=None)
        _crashlog.crumb("voice ended: queue restored (play=%s)" % vs["playing"])
        if vs["playing"]:
            prev = bool(getattr(self, "_allow_remote", False))
            self._allow_remote = True
            try:
                mc.playMessage(first)
            finally:
                self._allow_remote = prev
        with tolerated():
            self._rs_refresh_minis()


def _stack_has(name):
    for frame in jclass("java.lang.Throwable")().getStackTrace():
        if str(frame.getMethodName()) == name:
            return True
    return False
