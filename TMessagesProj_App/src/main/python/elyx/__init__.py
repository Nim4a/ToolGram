"""Minimal elyx compatibility module for Music+ bundled in ToolGram."""
import json
import os
from java import jclass

_HERE = os.path.dirname(os.path.abspath(__file__))

with open(os.path.join(_HERE, "_metainfo.json"), "r", encoding="utf-8") as _f:
    metainfo = json.load(_f)

with open(os.path.join(_HERE, "_strings.json"), "r", encoding="utf-8") as _f:
    _ALL_STRINGS = json.load(_f)


class _Strings:
    def __init__(self, all_strings):
        self.all_strings = all_strings

    @staticmethod
    def _current_lang():
        try:
            lc = jclass("org.telegram.messenger.LocaleController").getInstance()
            info = lc.getCurrentLocaleInfo()
            if info is not None:
                code = str(getattr(info, "shortName", "") or "").lower().split("-")[0].split("_")[0]
                if code:
                    return code
        except Exception:
            pass
        try:
            code = str(jclass("java.util.Locale").getDefault().getLanguage() or "").lower()
            if code:
                return code
        except Exception:
            pass
        return "en"

    def _lookup(self, key, default=None, locale=None):
        lang = (locale or self._current_lang() or "en").lower()
        table = self.all_strings.get(lang)
        if table and key in table and table[key] is not None:
            return table[key]
        en = self.all_strings.get("en", {})
        if key in en and en[key] is not None:
            return en[key]
        return default if default is not None else key

    def get(self, key, default=None):
        return self._lookup(key, default)

    def get_with_locale(self, key, default=None, locale=None):
        return self._lookup(key, default, locale)

    def __getitem__(self, key):
        if key == "all_strings":
            return self.all_strings
        return self._lookup(key)

    def __call__(self, key, *args, default=None, locale=None, **kwargs):
        val = self._lookup(key, default, locale)
        if isinstance(val, str) and (args or kwargs):
            try:
                return val.format(*args, **kwargs)
            except Exception:
                return val
        return val


strings = _Strings(_ALL_STRINGS)
