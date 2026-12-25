"""Minimal hook_utils shim for Music+ in ToolGram, with cached field/class lookup."""
import traceback
from java import jclass
from android_utils import log

_CLASS_CACHE = {}
_FIELD_CACHE = {}
_MISSING = object()


def find_class(class_name):
    if not isinstance(class_name, str):
        return None
    cached = _CLASS_CACHE.get(class_name, _MISSING)
    if cached is not _MISSING:
        return cached
    try:
        cls = jclass(class_name)
        _CLASS_CACHE[class_name] = cls
        return cls
    except Exception as e:
        log(f"find_class('{class_name}') failed: {e}")
        _CLASS_CACHE[class_name] = None
        return None


def _find_field(obj, field_name):
    cls = obj.getClass()
    key = (str(cls.getName()), field_name)
    cached = _FIELD_CACHE.get(key, _MISSING)
    if cached is not _MISSING:
        return cached
    cur = cls
    while cur is not None:
        try:
            f = cur.getDeclaredField(field_name)
            f.setAccessible(True)
            _FIELD_CACHE[key] = f
            return f
        except Exception:
            cur = cur.getSuperclass()
    _FIELD_CACHE[key] = None
    return None


def get_private_field(obj, field_name):
    if obj is None or not isinstance(field_name, str):
        return None
    try:
        f = _find_field(obj, field_name)
        if f is None:
            return None
        return f.get(obj)
    except Exception as e:
        log(f"get_private_field('{field_name}') error: {e}\n{traceback.format_exc()}")
        return None


def set_private_field(obj, field_name, new_value):
    if obj is None or not isinstance(field_name, str):
        return False
    try:
        f = _find_field(obj, field_name)
        if f is None:
            return False
        f.set(obj, new_value)
        return True
    except Exception as e:
        log(f"set_private_field('{field_name}') error: {e}\n{traceback.format_exc()}")
        return False
