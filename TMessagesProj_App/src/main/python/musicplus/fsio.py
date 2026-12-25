"""Shared file helpers: the only module that writes, replaces or deletes files for this plugin.

Everything lands in the plugin's own folders (cache dir / app files dir sub-folders it creates itself) or in
user-chosen export files. atomic() writes to "<path>.tmp" and swaps it in, so a crash never leaves a half-file.
"""
import contextlib
import json
import os

from .compat import jclass
from .safe import tolerated


def remove(path):
    with tolerated():
        os.remove(path)


def clear_dir(path):
    with tolerated():
        for name in os.listdir(path):
            remove(os.path.join(path, name))


def cache_subdir(ctx, name, fresh=False):
    """<external cache or cache>/<name>, created if missing and emptied first when fresh=True."""
    base = ctx.getExternalCacheDir() or ctx.getCacheDir()
    dd = jclass("java.io.File")(base, name)
    dd.mkdirs()
    d = str(dd.getAbsolutePath())
    if fresh:
        clear_dir(d)
    return d


@contextlib.contextmanager
def atomic(path, mode="wb", sync=True, **kw):
    tmp = path + ".tmp"
    try:
        with open(tmp, mode, **kw) as fh:
            yield fh
            fh.flush()
            if sync:
                with tolerated():
                    os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        remove(tmp)
        raise


def write_text(path, text, encoding="utf-8"):
    with open(path, "w", encoding=encoding, errors="replace") as fh:
        fh.write(text)


def read_text(path, encoding="utf-8"):
    with open(path, "r", encoding=encoding, errors="replace") as fh:
        return fh.read()


def write_json(path, obj):
    with atomic(path, "w", sync=False) as fh:
        json.dump(obj, fh)


def read_json(path, default=None):
    try:
        with open(path, "r") as fh:
            return json.load(fh)
    except Exception:
        return default
