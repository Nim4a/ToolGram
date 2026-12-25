from typing import Any, Optional

from .compat import find_class, jclass
from .safe import tolerated

_MISSING = object()


_FIELDS = {}
_JCLS = {}


def jcls(name: str) -> Optional[Any]:
    cached = _JCLS.get(name, _MISSING)
    if cached is not _MISSING:
        return cached
    cls = find_class(name)
    if cls is None:
        _JCLS[name] = None
        return None
    if hasattr(cls, "getDeclaredMethod"):
        _JCLS[name] = cls
        return cls
    for attr in ("class_", "__javaclass__"):
        with tolerated():
            value = getattr(cls, attr)
            if hasattr(value, "getDeclaredMethod"):
                _JCLS[name] = value
                return value
    with tolerated():
        if jclass is not None:
            loader = jclass("org.telegram.messenger.ApplicationLoader").applicationContext.getClassLoader()
            c = jclass("java.lang.Class").forName(name, True, loader)
            _JCLS[name] = c
            return c
    _JCLS[name] = None
    return None


def _scan_field(cls: Any, name: str) -> Any:
    cur = cls
    while cur is not None:
        with tolerated():
            handle = cur.getDeclaredField(name)
            handle.setAccessible(True)
            return handle
        cur = cur.getSuperclass()
    return None


def field(obj: Any, name: str) -> Any:
    if obj is None:
        return None
    cls = obj.getClass()
    key = (str(cls.getName()), name)
    handle = _FIELDS.get(key, _MISSING)
    if handle is _MISSING:
        handle = _FIELDS[key] = _scan_field(cls, name)
    if handle is None:
        return None
    with tolerated():
        return handle.get(obj)
    return None


_METHODS = {}


def _find_method(obj: Any, name: str, argc: int) -> Optional[Any]:
    cls = obj.getClass()
    key = (str(cls.getName()), name, argc)
    if key not in _METHODS:
        _METHODS[key] = _scan_method(cls, name, argc)
    return _METHODS[key]


def _scan_method(cls: Any, name: str, argc: int) -> Optional[Any]:
    while cls is not None:
        for method in cls.getDeclaredMethods():
            if method.getName() == name and method.getParameterCount() == argc:
                return method
        cls = cls.getSuperclass()
    return None


def invoke(obj: Any, name: str, *args: Any) -> Any:
    try:
        return getattr(obj, name)(*args)
    except Exception as first:
        method = _find_method(obj, name, len(args))
        if method is None:
            raise first
        method.setAccessible(True)
        return method.invoke(obj, *args)


_SYS = []


def identity_hash(obj: Any) -> int:
    if not _SYS:
        _SYS.append(jclass("java.lang.System"))
    return int(_SYS[0].identityHashCode(obj))
