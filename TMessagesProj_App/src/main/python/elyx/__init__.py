"""Minimal elyx compatibility module for Music+ bundled in ToolGram."""
import json
import os
import pkgutil
from java import jclass

_HERE = os.path.dirname(os.path.abspath(__file__))
_ASSETS_DIR = os.path.join(_HERE, "assets")

with open(os.path.join(_HERE, "_metainfo.json"), "r", encoding="utf-8") as _f:
    metainfo = json.load(_f)

with open(os.path.join(_HERE, "_strings.json"), "r", encoding="utf-8") as _f:
    _ALL_STRINGS = json.load(_f)


class _AssetEntry:
    def __init__(self, key: str):
        self.key = str(key).lstrip("/\\")
        self._bytes = None
        self._path = None

    def content_bytes(self) -> bytes:
        if self._bytes is not None:
            return self._bytes
        disk_path = os.path.join(_ASSETS_DIR, self.key)
        if os.path.isfile(disk_path):
            with open(disk_path, "rb") as f:
                self._bytes = f.read()
                return self._bytes
        data = pkgutil.get_data("elyx", f"assets/{self.key}")
        if data is None:
            raise FileNotFoundError(f"elyx asset not found: {self.key}")
        self._bytes = data
        return self._bytes

    @property
    def path_str(self) -> str:
        if self._path is not None and os.path.isfile(self._path):
            return self._path
        disk_path = os.path.join(_ASSETS_DIR, self.key)
        if os.path.isfile(disk_path):
            self._path = disk_path
            return self._path
        data = self.content_bytes()
        try:
            ctx = jclass("org.telegram.messenger.ApplicationLoader").applicationContext
            base = str((ctx.getCacheDir() or ctx.getFilesDir()).getAbsolutePath())
        except Exception:
            base = _HERE
        cache_dir = os.path.join(base, "musicplus_assets")
        os.makedirs(cache_dir, exist_ok=True)
        out = os.path.join(cache_dir, os.path.basename(self.key))
        if not os.path.isfile(out) or os.path.getsize(out) != len(data):
            tmp = out + ".tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, out)
        self._path = out
        return self._path


class _Assets:
    def __init__(self):
        self._cache = {}

    def __getitem__(self, key: str) -> _AssetEntry:
        k = str(key)
        ent = self._cache.get(k)
        if ent is None:
            ent = _AssetEntry(k)
            self._cache[k] = ent
        return ent

    def get(self, key: str, default=None):
        try:
            ent = self[key]
            ent.content_bytes()
            return ent
        except Exception:
            return default


assets = _Assets()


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
