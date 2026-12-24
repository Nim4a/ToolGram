"""Minimal ui.bulletin shim wrapping Telegram's BulletinFactory."""
from java import jclass
from android_utils import run_on_ui_thread, log
from client_utils import get_last_fragment


class BulletinHelper:
    DURATION_SHORT = 1500
    DURATION_LONG = 2750
    DURATION_PROLONG = 5000

    @classmethod
    def _factory(cls, fragment=None):
        BF = jclass("org.telegram.ui.Components.BulletinFactory")
        frag = fragment or get_last_fragment()
        if frag is not None:
            try:
                return BF.of(frag)
            except Exception:
                pass
        return BF.global_()

    @classmethod
    def show_info(cls, message, fragment=None):
        def _task():
            try:
                R_raw = jclass("org.telegram.messenger.R$raw")
                cls._factory(fragment).createSimpleBulletin(int(R_raw.info), str(message)).show()
            except Exception as e:
                log(f"BulletinHelper.show_info fallback: {e}")
                cls._toast(message, False)

        run_on_ui_thread(_task)

    @classmethod
    def show_error(cls, message, fragment=None):
        def _task():
            try:
                cls._factory(fragment).createErrorBulletin(str(message)).show()
            except Exception as e:
                log(f"BulletinHelper.show_error fallback: {e}")
                cls._toast(message, True)

        run_on_ui_thread(_task)

    @classmethod
    def show_success(cls, message, fragment=None):
        def _task():
            try:
                cls._factory(fragment).createSuccessBulletin(str(message)).show()
            except Exception as e:
                log(f"BulletinHelper.show_success fallback: {e}")
                cls._toast(message, False)

        run_on_ui_thread(_task)

    @classmethod
    def info(cls, message, fragment=None):
        cls.show_info(message, fragment)

    @classmethod
    def error(cls, message, fragment=None):
        cls.show_error(message, fragment)

    @classmethod
    def _toast(cls, message, long_duration=False):
        try:
            ctx = jclass("org.telegram.messenger.ApplicationLoader").applicationContext
            jclass("android.widget.Toast").makeText(ctx, str(message), 1 if long_duration else 0).show()
        except Exception:
            pass
