"""Keeps cover-art backdrops honest.

A tinted backdrop behind round-clipped art bleeds through the anti-aliased edge as
coloured specks, so the backdrop is removed while real art is showing and restored
(with the placeholder glyph) when there is none.
"""
from .compat import dynamic_proxy, find_class, jclass
from .android import _proxies
from .safe import tolerated

_DELEGATE = None
_RECHECK_MS = (350, 1200, 3000, 6500)


def _delegate_cls():
    global _DELEGATE
    if _DELEGATE is None:
        iface = jclass("org.telegram.messenger.ImageReceiver$ImageReceiverDelegate")

        class D(dynamic_proxy(iface)):
            def __init__(self, fn):
                super().__init__()
                self.fn = fn

            def didSetImage(self, *a):
                try:
                    self.fn()
                except Exception:
                    pass

            def onAnimationReady(self, *a):
                pass

            def didSetImageBitmap(self, *a):
                pass

        _DELEGATE = D
    return _DELEGATE


def has_art(art):
    try:
        return art.getImageReceiver().getBitmap() is not None
    except Exception:
        return False


def bind(art, host, bg, glyph=None):
    """art: BackupImageView, host: view that owns the backdrop `bg`, glyph: placeholder view."""
    if art is None or host is None:
        return
    state = {"has": None}
    # A view clips to its background's outline, so swap in a transparent copy
    # (same shape and radius) instead of removing it: overlays stay rounded.
    clear = None
    with tolerated():
        clear = bg.getConstantState().newDrawable().mutate()
        clear.setColor(0)
    _, _, Run = _proxies()

    def sync(settled=False):
        has = has_art(art)
        if has != state["has"]:
            state["has"] = has
            with tolerated():
                host.setBackground(clear if has else bg)
        if glyph is not None:
            with tolerated():
                if has:
                    glyph.setVisibility(8)
                elif settled:
                    glyph.setVisibility(0)

    with tolerated():
        art.getImageReceiver().setDelegate(_delegate_cls()(sync))
    for ms in _RECHECK_MS:
        with tolerated():
            art.postDelayed(Run(lambda: sync(True)), ms)
    sync()
