from ..compat import find_class, run_on_ui_thread
from ..android import _proxy
from ..safe import tolerated

_EVENTS = ("messagePlayingDidStart", "messagePlayingDidReset", "messagePlayingPlayStateChanged",
           "messagePlayingDidSeek")
_FOLLOW_MS = (350, 900)


class _QueueEditorPlaybackEvents:
    """Wakes the mini player / lyrics loops from Telegram's playback events.

    Telegram's MediaController posts these through NotificationCenter.getInstance(account).
    messagePlayingProgressDidChanged is deliberately NOT observed: it fires about every 17 ms,
    and every callback is a Java -> Python crossing, which costs more than the timers it would replace.
    The timers stay as a bounded safety net; the events only let them sleep longer while idle.
    """

    _pev = None
    _pev_pending = False

    def _pev_ok(self):
        return self._pev is not None

    def _pev_install(self):
        if self._pev is not None:
            return
        with tolerated():
            NC = find_class("org.telegram.messenger.NotificationCenter")
            UC = find_class("org.telegram.messenger.UserConfig")
            L = _proxy("org.telegram.messenger.NotificationCenter$NotificationCenterDelegate",
                       "didReceivedNotification")
            listener = L(self._pev_on)
            ids = []
            for name in _EVENTS:
                with tolerated():
                    ids.append(int(getattr(NC, name)))
            if not ids:
                return
            hooked = []
            for acc in range(int(UC.MAX_ACCOUNT_COUNT)):
                with tolerated():
                    nc = NC.getInstance(acc)
                    for eid in ids:
                        nc.addObserver(listener, eid)
                    hooked.append(acc)
            if hooked:
                self._pev = (NC, listener, tuple(ids), tuple(hooked))

    def _pev_remove(self):
        ev, self._pev = self._pev, None
        self._pev_pending = False
        if ev is None:
            return
        NC, listener, ids, accounts = ev
        for acc in accounts:
            with tolerated():
                nc = NC.getInstance(acc)
                for eid in ids:
                    nc.removeObserver(listener, eid)

    def _pev_on(self, *a):
        if self._pev_pending:
            return
        self._pev_pending = True
        run_on_ui_thread(self._pev_kick)

    def _pev_kick(self):
        self._pev_pending = False
        if self._pev is None:
            return
        alive = False
        with tolerated():
            alive = bool(self.dialog.isShowing()) and not getattr(self, "_cancelled", False)
        if not alive:
            return
        mini = getattr(self, "mini_run", None)
        if mini is not None:
            self.handler.removeCallbacks(mini)
            self.handler.post(mini)
        if self._lyr_running:
            self.handler.removeCallbacks(self.lyr_run)
            self.handler.post(self.lyr_run)
        for d in _FOLLOW_MS:
            self.handler.postDelayed(self.Run(self._pev_follow), d)

    def _pev_follow(self):
        with tolerated():
            if self.dialog.isShowing():
                self._mini_update()
                self._tint_poll()

    def _mini_delay(self):
        if self._pev is None:
            return 500
        st = self.__dict__.get("_mini_state")
        playing = isinstance(st, tuple) and len(st) == 2 and st[0] == "pl" and not st[1]
        return 500 if playing else 2000
