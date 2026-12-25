import json
import time

from ..safe import tolerated








GITHUB_URL = "https://github.com/hesCalledAJ/MusicPlus"
TELEGRAM_URL = "https://t.me/AJ_Plugins"


DONATE_ADDRESS = "UQDcc6godIrLI1Mi_jYNoIQ0NkunGZ4G7k608mnpGq-O72S7"
DONATE_URL = "https://t.me/sendgrams?to=" + DONATE_ADDRESS

DAY = 86400.0


MIN_AGE_DAYS = 1
MIN_OPENS = 3
MIN_ACTIVE_DAYS = 1
UPDATE_QUIET_DAYS = 0


GLOBAL_COOLDOWN_DAYS = 5
SNOOZE_DAYS = (10, 30)
IGNORE_SNOOZE_DAYS = 2
IGNORES_BEFORE_STRIKE = 3
DONE_SNOOZE_DAYS = {"donate": 365}


DONATE_MIN_AGE_DAYS = 7
DONATE_MIN_OPENS = 10


DWELL_S = 12
IDLE_S = 2
RETRY_S = 8
MAX_CHECKS = 8
AUTO_HIDE_S = 20

ORDER = ("look", "github", "telegram", "donate")

CARDS = {
    "look": {
        "url": lambda: "settings",
        "icons": ("msg_theme", "msg_palette", "msg_colors"),
        "glyph": "\u2726",
        "title": "cta_look_title",
        "text": "cta_look_text",
        "action": "cta_look_action",
    },
    "github": {
        "url": lambda: GITHUB_URL,
        "icons": ("msg_link2", "msg_link", "msg_instant_link"),
        "glyph": "★",
        "title": "cta_github_title",
        "text": "cta_github_text",
        "action": "cta_github_action",
    },
    "telegram": {
        "url": lambda: TELEGRAM_URL,
        "icons": ("msg_channel", "msg_send", "input_send"),
        "glyph": "➤",
        "title": "cta_channel_title",
        "text": "cta_channel_text",
        "action": "cta_channel_action",
    },
    "donate": {
        "url": lambda: DONATE_URL,
        "icons": ("msg_gift", "menu_gift", "msg_premium_gift", "msg_stars_gift"),
        "glyph": "♥",
        "title": "cta_donate_title",
        "text": "cta_donate_text",
        "action": "cta_donate_action",
    },
}

_KEY = "cta_state_v1"


def _today(now):
    return int(now // DAY)


class _PluginCta:
    pass

    def _cta_state(self):
        st = getattr(self, "_cta_cache", None)
        if st is not None:
            return st
        st = {}
        with tolerated():
            st = json.loads(self.get_setting(_KEY, "") or "{}")
        if not isinstance(st, dict):
            st = {}
        st.setdefault("first", 0.0)
        st.setdefault("opens", 0)
        st.setdefault("days", [])
        st.setdefault("last_shown", 0.0)
        st.setdefault("ver", "")
        st.setdefault("ver_ts", 0.0)
        st.setdefault("cards", {})
        self._cta_cache = st
        return st

    def _cta_save(self):
        with tolerated():
            self.set_setting(_KEY, json.dumps(self._cta_state()))

    def _cta_card(self, cid):
        return self._cta_state()["cards"].setdefault(
            cid, {"shown": 0, "dismissed": 0, "ignored": 0, "snooze_until": 0.0, "done": False, "off": False})

    def _cta_enabled(self):
        return True

    def _cta_note_open(self, now=None):
        pass
        now = time.time() if now is None else float(now)
        st = self._cta_state()
        if not st["first"]:
            st["first"] = now
        ver = str(getattr(self, "_PLUGIN_VERSION_STR", "") or _plugin_version())
        if st["ver"] != ver:
            if st["ver"]:
                st["ver_ts"] = now
            st["ver"] = ver
        st["opens"] = int(st["opens"]) + 1
        d = _today(now)
        if d not in st["days"]:
            st["days"] = (list(st["days"]) + [d])[-60:]
        self._cta_save()

    def _cta_eligible(self, cid, now):
        st = self._cta_state()
        c = self._cta_card(cid)
        if c["off"] or c["done"] or now < float(c["snooze_until"]):
            return False
        if not CARDS[cid]["url"]():
            return False
        if cid == "donate":
            age = (now - st["first"]) / DAY
            if age < DONATE_MIN_AGE_DAYS or st["opens"] < DONATE_MIN_OPENS:
                return False
            others = [st["cards"].get(o) for o in ORDER if o not in ("donate", "look")]
            if not any(o and (o["shown"] or o["done"]) for o in others):
                return False
        return True

    def _cta_pick(self, now=None):
        pass
        now = time.time() if now is None else float(now)
        if not self._cta_enabled():
            return None
        st = self._cta_state()
        if not st["first"]:
            return None
        if self._cta_eligible("look", now):
            return "look"
        if (now - st["first"]) / DAY < MIN_AGE_DAYS:
            return None
        if st["opens"] < MIN_OPENS or len(st["days"]) < MIN_ACTIVE_DAYS:
            return None
        if st["ver_ts"] and (now - st["ver_ts"]) / DAY < UPDATE_QUIET_DAYS:
            return None
        if st["last_shown"] and (now - st["last_shown"]) / DAY < GLOBAL_COOLDOWN_DAYS:
            return None
        for cid in ORDER:
            if self._cta_eligible(cid, now):
                return cid
        return None

    def _cta_record(self, cid, event, now=None):
        pass
        now = time.time() if now is None else float(now)
        st = self._cta_state()
        c = self._cta_card(cid)
        if event == "shown":
            c["shown"] += 1
            st["last_shown"] = now
        elif event == "dismissed":
            c["dismissed"] += 1
            n = c["dismissed"]
            if n > len(SNOOZE_DAYS):
                c["off"] = True
            else:
                c["snooze_until"] = now + SNOOZE_DAYS[n - 1] * DAY
        elif event == "ignored":
            c["ignored"] += 1
            if c["ignored"] >= IGNORES_BEFORE_STRIKE:
                c["ignored"] = 0
                self._cta_record(cid, "dismissed", now)
                return
            c["snooze_until"] = now + IGNORE_SNOOZE_DAYS * DAY
        elif event == "opened":
            c["done"] = True
            c["snooze_until"] = now + DONE_SNOOZE_DAYS.get(cid, 36500) * DAY
            if cid in DONE_SNOOZE_DAYS:
                c["done"] = False
        elif event == "never":
            c["off"] = True
        self._cta_save()


def _plugin_version():
    with tolerated():
        from ..meta import _PLUGIN_VERSION
        return str(_PLUGIN_VERSION)
    return ""
