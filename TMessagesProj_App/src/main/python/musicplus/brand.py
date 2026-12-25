pass
from elyx import assets

ICON_W, ICON_H = 156, 192
_cache = []


def icon_bytes():
    return assets["brand_icon.png"].content_bytes()


def icon64_bytes():
    return assets["brand_icon64.png"].content_bytes()

