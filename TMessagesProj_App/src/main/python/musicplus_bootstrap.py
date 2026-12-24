"""Bootstrap entry point invoked by org.toolgram.musicplus.MusicPlusHost."""
import traceback
from android_utils import log
from base_plugin import get_menu_items

_PLUGIN = None


def start() -> bool:
    global _PLUGIN
    if _PLUGIN is not None:
        return True
    try:
        from musicplus.main import SmartMusicQueue
        plugin = SmartMusicQueue()
        plugin.on_plugin_load()
        _PLUGIN = plugin
        log("SmartMusicQueue loaded successfully")
        return True
    except Exception as e:
        log(f"SmartMusicQueue start failed: {e}\n{traceback.format_exc()}")
        return False


def get_plugin():
    return _PLUGIN


def open_player():
    if _PLUGIN is None:
        return
    try:
        _PLUGIN._open_queue_editor()
    except Exception as e:
        log(f"open_player failed: {e}\n{traceback.format_exc()}")


def dispatch_menu(menu_type: str, context_map=None):
    if _PLUGIN is None:
        return
    ctx = {}
    if context_map is not None:
        try:
            for k in context_map.keySet().toArray():
                ctx[str(k)] = context_map.get(k)
        except Exception:
            try:
                ctx = dict(context_map)
            except Exception:
                ctx = {}
    items = get_menu_items(str(menu_type))
    if not items:
        if str(menu_type) == "drawer_menu":
            open_player()
        return
    try:
        fn = items[0].on_click
        if fn is not None:
            fn(ctx)
    except Exception as e:
        log(f"dispatch_menu({menu_type}) failed: {e}\n{traceback.format_exc()}")


def get_settings_items():
    if _PLUGIN is None:
        return []
    try:
        return list(_PLUGIN.create_settings() or [])
    except Exception as e:
        log(f"create_settings failed: {e}\n{traceback.format_exc()}")
        return []


def get_setting(key: str, default=None):
    if _PLUGIN is None:
        return default
    return _PLUGIN.get_setting(str(key), default)


def set_setting(key: str, value):
    if _PLUGIN is None:
        return
    _PLUGIN.set_setting(str(key), value)
