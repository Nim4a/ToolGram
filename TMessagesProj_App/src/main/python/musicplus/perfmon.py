"""Recorder switched off: every entry point is a no-op. The debug build ships the real module."""


def call(kind, fn, *a):
    return fn(*a)


def wrap_hook(handler, target=""):
    return handler


def label(fn):
    return ""


def track(obj, name):
    pass


def track_anim(an, name):
    pass


def event(text):
    pass


def install(plugin):
    pass


def uninstall():
    pass
