"""Minimal android_utils shim for Music+ in ToolGram."""
import traceback
from java import dynamic_proxy, jclass

_Runnable = jclass("java.lang.Runnable")
_AndroidUtilities = jclass("org.telegram.messenger.AndroidUtilities")
_FileLog = jclass("org.telegram.messenger.FileLog")


def log(msg):
    try:
        _FileLog.d("[MusicPlus] " + str(msg))
    except Exception:
        print("[MusicPlus]", msg)


class _PyRunnable(dynamic_proxy(_Runnable)):
    def __init__(self, fn):
        super().__init__()
        self._fn = fn

    def run(self):
        try:
            self._fn()
        except Exception as e:
            log(f"UI runnable error: {e}\n{traceback.format_exc()}")


def run_on_ui_thread(func, delay=0):
    r = _PyRunnable(func)
    try:
        d = int(delay or 0)
        if d > 0:
            _AndroidUtilities.runOnUIThread(r, d)
        else:
            _AndroidUtilities.runOnUIThread(r)
    except Exception as e:
        log(f"run_on_ui_thread failed: {e}")
