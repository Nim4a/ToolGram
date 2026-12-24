"""Minimal hook_utils shim for Music+ in ToolGram."""
import traceback
from java import jclass
from android_utils import log


def find_class(class_name):
    if not isinstance(class_name, str):
        return None
    try:
        return jclass(class_name)
    except Exception as e:
        log(f"find_class('{class_name}') failed: {e}")
        return None


def _find_field(obj, field_name):
    cls = obj.getClass()
    while cls is not None:
        try:
            f = cls.getDeclaredField(field_name)
            f.setAccessible(True)
            return f
        except Exception:
            cls = cls.getSuperclass()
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
