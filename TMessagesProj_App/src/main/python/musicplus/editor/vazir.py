from ..safe import tolerated

_CACHE = {}


def has_arabic_script(text):
    for ch in text or "":
        o = ord(ch)
        if 0x0600 <= o <= 0x06FF or 0x0750 <= o <= 0x077F or 0xFB50 <= o <= 0xFDFF or 0xFE70 <= o <= 0xFEFF:
            return True
    return False


def typeface(ctx, weight):
    """Vazirmatn Typeface for 'bold' | 'medium' | 'regular' (only Regular is bundled, as assets/vazirmatn.ttf; bold is synthesized)."""
    if weight in _CACHE:
        return _CACHE[weight]
    tf = _CACHE.get("regular")
    if tf is None and "regular" not in _CACHE:
        with tolerated():
            from elyx import assets
            from ..android import _cls
            tf = _cls("android.graphics.Typeface").createFromFile(assets["vazirmatn.ttf"].path_str)
        _CACHE["regular"] = tf
    if tf is not None and weight == "bold":
        with tolerated():
            from ..android import _cls
            tf = _cls("android.graphics.Typeface").create(tf, 1)
    _CACHE[weight] = tf
    return tf
