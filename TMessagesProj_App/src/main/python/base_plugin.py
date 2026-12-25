"""Minimal base_plugin shim bridging Music+ to PyHookBridge and ToolGram settings/menus."""
import json
import os
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from java import jclass
from android_utils import log


class MenuItemType:
    MESSAGE_CONTEXT_MENU = "message_context_menu"
    CHAT_ACTION_MENU = "chat_action_menu"
    PROFILE_ACTION_MENU = "profile_action_menu"
    DRAWER_MENU = "drawer_menu"


@dataclass
class MenuItemData:
    menu_type: str
    text: str
    on_click: Callable[[Dict[str, Any]], Any] = field(default=None, repr=False)
    icon: Optional[str] = None
    priority: int = 0
    item_id: Optional[str] = None
    subtext: Optional[str] = None
    condition: Optional[str] = None


class MethodHook:
    def before_hooked_method(self, param):
        pass

    def after_hooked_method(self, param):
        pass


_SETTINGS_LOCK = threading.Lock()
_MENU_LOCK = threading.Lock()
_MENUS: Dict[str, MenuItemData] = {}
_MENU_ORDER: List[str] = []
_CACHED_SETTINGS_PATH: Optional[str] = None


def _settings_path():
    global _CACHED_SETTINGS_PATH
    if _CACHED_SETTINGS_PATH is not None:
        return _CACHED_SETTINGS_PATH
    try:
        ctx = jclass("org.telegram.messenger.ApplicationLoader").applicationContext
        if ctx is not None:
            _CACHED_SETTINGS_PATH = os.path.join(str(ctx.getFilesDir().getAbsolutePath()), "toolgram_musicplus_settings.json")
            return _CACHED_SETTINGS_PATH
    except Exception:
        pass
    base = os.environ.get("HOME", ".")
    return os.path.join(base, "toolgram_musicplus_settings.json")


class _SettingsStore:
    def __init__(self):
        self._data: Optional[Dict[str, Any]] = None

    def _ensure_loaded(self):
        if self._data is not None:
            return
        path = _settings_path()
        try:
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8") as f:
                    obj = json.load(f)
                if isinstance(obj, dict):
                    self._data = obj
                    return
        except Exception as e:
            log(f"settings load error: {e}")
        self._data = {}

    def get(self, key: str, default: Any = None) -> Any:
        with _SETTINGS_LOCK:
            self._ensure_loaded()
            if key in self._data:
                return self._data[key]
            return default

    def set(self, key: str, value: Any) -> None:
        with _SETTINGS_LOCK:
            self._ensure_loaded()
            self._data[key] = value
            path = _settings_path()
            tmp = path + ".tmp"
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(self._data, f, ensure_ascii=False)
                os.replace(tmp, path)
            except Exception as e:
                log(f"settings save error for {key}: {e}")


_STORE = _SettingsStore()


def get_menu_items(menu_type: str) -> List[MenuItemData]:
    with _MENU_LOCK:
        items = [
            _MENUS[mid]
            for mid in _MENU_ORDER
            if mid in _MENUS and _MENUS[mid].menu_type == menu_type
        ]
    items.sort(key=lambda it: it.priority, reverse=True)
    return items


class BasePlugin:
    id: str = "aj_music_plus"
    name: str = "Music +"
    version: str = "2.0.1"

    def log(self, message: Any) -> None:
        log(message)

    def get_setting(self, key: str, default: Any = None) -> Any:
        return _STORE.get(str(key), default)

    def set_setting(self, key: str, value: Any, reload_settings: bool = False) -> None:
        _STORE.set(str(key), value)
        if str(key) == "chat_music_card":
            try:
                jclass("org.toolgram.musicplus.PyHookBridge").setChatCardEnabled(bool(value))
            except Exception:
                pass
        if reload_settings:
            try:
                jclass("org.toolgram.musicplus.MusicPlusHost").notifySettingsReload()
            except Exception:
                pass

    def reload_settings(self) -> None:
        try:
            jclass("org.toolgram.musicplus.MusicPlusHost").notifySettingsReload()
        except Exception:
            pass

    def hook_method(self, member, handler: MethodHook):
        if member is None or handler is None:
            return None
        try:
            return jclass("org.toolgram.musicplus.PyHookBridge").hookMethod(member, handler)
        except Exception as e:
            log(f"hook_method({member}) failed: {e}")
            return None

    def hook_all_methods(self, clazz, method_name: str, handler: MethodHook):
        if clazz is None or not method_name or handler is None:
            return []
        try:
            res = jclass("org.toolgram.musicplus.PyHookBridge").hookAllMethods(
                clazz, str(method_name), handler
            )
            return list(res) if res is not None else []
        except Exception as e:
            log(f"hook_all_methods({clazz}, {method_name}) failed: {e}")
            return []

    def unhook_method(self, handle) -> None:
        if handle is None:
            return
        try:
            jclass("org.toolgram.musicplus.PyHookBridge").unhook(handle)
        except Exception as e:
            log(f"unhook_method failed: {e}")

    def add_menu_item(self, item: MenuItemData) -> Optional[str]:
        if item is None or not item.menu_type:
            return None
        mid = item.item_id or f"{item.menu_type}_{len(_MENUS)}"
        with _MENU_LOCK:
            _MENUS[mid] = item
            if mid not in _MENU_ORDER:
                _MENU_ORDER.append(mid)
        return mid

    def remove_menu_item(self, item_id: str) -> bool:
        with _MENU_LOCK:
            removed = _MENUS.pop(item_id, None) is not None
            if item_id in _MENU_ORDER:
                _MENU_ORDER.remove(item_id)
            return removed
