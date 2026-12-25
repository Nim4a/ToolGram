class tolerated:
    __slots__ = ()

    def __enter__(self) -> None:
        return None

    def __exit__(self, exc_type, exc, tb) -> bool:
        return exc_type is not None and issubclass(exc_type, Exception)


def report_exception(exc: BaseException) -> None:
    return None


def release_java(obj, keep=()) -> None:
    """Chaquopy keeps a Python object alive for as long as a Java listener points at it, and keeps the Java
    object alive for as long as Python points at it. When both point at each other neither side can free
    them. Dropping the Python side's references to views and listeners on a finished object breaks that."""
    try:
        from .compat import jclass
        java_object = jclass("java.lang.Object")
    except Exception:
        return

    def holds(v, deep=True):
        if isinstance(v, java_object):
            return True
        if deep and isinstance(v, (list, tuple, set)):
            return any(holds(x, False) for x in list(v)[:4])
        if deep and isinstance(v, dict):
            return any(holds(x, False) for x in list(v.values())[:4])
        return False

    for k, v in list(obj.__dict__.items()):
        if k in keep:
            continue
        with tolerated():
            if holds(v):
                obj.__dict__[k] = type(v)() if isinstance(v, (list, dict, set)) else None
