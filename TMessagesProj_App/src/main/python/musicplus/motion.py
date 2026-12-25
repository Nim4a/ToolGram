"""Animated covers: Yandex Music videoshots first, then Apple Music motion artwork.
Both are unofficial endpoints. Blocking: call off the UI thread."""
import base64
import gzip
import hashlib
import json
import os
import re
import ssl
import threading
import time
import unicodedata
from urllib.parse import urlencode, urljoin
from urllib.error import HTTPError
from urllib.request import Request, urlopen

_UA = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/126 Safari/537.36"
_WEB = "https://music.apple.com"
_MISS_TTL = 7 * 86400
_MAX_FILE = 30 * 1024 * 1024
_MAX_CACHE = 150 * 1024 * 1024
_token = [None]
_tl = threading.local()  # every lookup thread keeps its own trail, so two songs never mix their lines
_Y_OFF = [0.0]  # Yandex answered 451 (blocked in this region): leave it alone for a while


def _trail():
    if not hasattr(_tl, "lines"):
        _tl.lines = []
    return _tl.lines


def log(msg):
    t = _trail()
    t.append(time.strftime("%H:%M:%S ") + str(msg)[:300])
    del t[:-120]


def _ctx():
    c = ssl.create_default_context()
    if hasattr(ssl, "OP_IGNORE_UNEXPECTED_EOF"):  # servers/proxies that close TLS without close_notify
        c.options |= ssl.OP_IGNORE_UNEXPECTED_EOF
    return c


def _java_get(url, headers, limit):
    """Same request through Android's own network stack (system certificates, VPN and proxy aware)."""
    from .android import _cls
    from .compat import jarray, jbyte
    conn = _cls("java.net.URL")(url).openConnection()
    conn.setConnectTimeout(15000)
    conn.setReadTimeout(15000)
    for k, v in headers.items():
        if k.lower() != "accept-encoding":
            conn.setRequestProperty(k, v)
    code = int(conn.getResponseCode())
    if code >= 400:
        raise HTTPError(url, code, "HTTP %d via Android" % code, None, None)
    ins = conn.getInputStream()
    out, buf = _cls("java.io.ByteArrayOutputStream")(), jarray(jbyte)(16384)
    total = 0
    while True:
        n = int(ins.read(buf))
        if n < 0:
            break
        total += n
        if total > limit:
            raise ValueError("response too large")
        out.write(buf, 0, n)
    ins.close()
    return bytes(out.toByteArray())


def _err(e):
    code = getattr(e, "code", None) or getattr(e, "reason", None)
    return "%s: %s%s" % (type(e).__name__, str(e)[:160], " [%s]" % code if code else "")


def reset():
    del _trail()[:]


def log_text():
    return "\n".join(_trail())


def _get(url, headers=None, limit=8 * 1024 * 1024):
    h = {"User-Agent": _UA, "Accept-Encoding": "gzip"}
    h.update(headers or {})
    t0 = time.monotonic()
    try:
        try:
            with urlopen(Request(url, headers=h), timeout=15, context=_ctx()) as r:
                data = r.read(limit + 1)
                if len(data) > limit:
                    raise ValueError("response too large")
                out = gzip.decompress(data) if r.headers.get("Content-Encoding") == "gzip" else data
                log("GET %s -> %s, %d bytes, %.1fs" % (url[:110], getattr(r, "status", "?"), len(out),
                                                      time.monotonic() - t0))
                return out
        except HTTPError:
            raise  # the server answered; another stack would get the same answer
        except (OSError, ssl.SSLError) as e:  # TLS / connection trouble: retry once through Android
            log("GET %s python network failed (%s), retrying via Android" % (url[:80], _err(e)[:90]))
            out = _java_get(url, h, limit)
            log("GET %s -> via Android, %d bytes, %.1fs" % (url[:110], len(out), time.monotonic() - t0))
            return out
    except Exception as e:
        log("GET %s FAILED %s" % (url[:110], _err(e)))
        raise


def _text(url, headers=None):
    return _get(url, headers).decode("utf-8", "replace")


def _norm(s):
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = re.sub(r"\(.*?\)|\[.*?\]|\bfeat\.?\b.*|\bft\.?\b.*", " ", s)
    return " ".join(re.findall(r"\w+", s))


def _albums(artist, title):
    """Album ids of songs that really match: a wrong animated cover is worse than none."""
    q = urlencode({"term": "%s %s" % (artist, title), "entity": "song", "limit": 12})
    res = json.loads(_text("https://itunes.apple.com/search?" + q)).get("results") or []
    t, a, out = _norm(title), set(_norm(artist).split()), []
    log("iTunes search '%s - %s': %d results" % (artist, title, len(res)))
    for r in res:
        cid = r.get("collectionId")
        if cid and t and _norm(r.get("trackName")) == t and a & set(_norm(r.get("artistName")).split()) \
                and cid not in out:
            out.append(cid)
    log("iTunes matching albums: %s" % (out[:4] or "none (title/artist did not match)"))
    return out[:4]


_JWT_ES = re.compile(r"eyJhbGciOiJFUzI1NiI[\w-]+\.eyJ[\w-]+\.[\w-]+")  # header {"alg":"ES256",...}
_JWT_ANY = re.compile(r"eyJ[\w-]{8,}\.eyJ[\w-]{8,}\.[\w-]{20,}")  # any header order: alg first or kid first
_CHUNK = re.compile(r"""["'`]((?:\.{0,2}/|/?assets/)?[\w~.@-]+\.js)["'`]""")  # lazy chunks named inside a bundle


def _alive(tok):
    """False for a token whose exp claim is already in the past."""
    try:
        pay = tok.split(".")[1]
        exp = json.loads(base64.urlsafe_b64decode(pay + "=" * (-len(pay) % 4))).get("exp")
        return not exp or exp > time.time() + 300
    except Exception:
        return True


def _find_token(text, where):
    if "eyJ" not in text:
        return None
    for pat in (_JWT_ES, _JWT_ANY):  # token characters are never percent-encoded, so no unquoting is needed
        for m in pat.finditer(text):
            if _alive(m.group(0)):
                log("web token found in %s" % where)
                return m.group(0)
    return None


def _chunks(text, base):
    """Script files a bundle loads lazily (the token often moves into one of them)."""
    out = []
    for m in _CHUNK.finditer(text):
        ref = m.group(1)
        if ref.startswith("assets/"):
            ref = "/" + ref
        if not ref.startswith(("/", ".")):
            ref = "./" + ref
        u = urljoin(base, ref)
        if u.startswith(_WEB + "/assets/") and u not in out:
            out.append(u)
    return out


def _fetch_token():
    log("fetching Apple web token")
    page = _text(_WEB + "/us/browse")
    tok = _find_token(page, "the page itself")
    if tok:
        return tok
    srcs = re.findall(r'(?:src|href)="((?:https://[^"/]*apple\.com)?/assets/[^"]+?\.js)"', page)
    srcs = [urljoin(_WEB, u) for u in dict.fromkeys(srcs)]
    # the main bundle first: names with index / main / app / musickit, then the rest
    srcs.sort(key=lambda u: 0 if re.search(r"/(index|main|app|musickit)", u) else 1)
    log("page has %d script files: %s" % (len(srcs), ", ".join(u.rsplit("/", 1)[-1][:28] for u in srcs[:8])))
    queue, seen, checked, hint = list(srcs[:8]), set(), 0, []
    while queue and checked < 14:
        src = queue.pop(0)
        if src in seen:
            continue
        seen.add(src)
        name = src.rsplit("/", 1)[-1]
        try:
            text = _text(src)
        except Exception as e:
            log("script %s skipped: %s" % (name[:30], _err(e)[:80]))
            continue
        checked += 1
        tok = _find_token(text, name)
        if tok:
            return tok
        hint.append("%s:%d eyJ" % (name[:18], text.count("eyJ")))
        more = [u for u in _chunks(text, src) if u not in seen and u not in queue]
        # chunks that look like config / api / token / musickit first
        more.sort(key=lambda u: 0 if re.search(r"musickit|config|token|auth|api|env|constants", u, re.I) else 1)
        log("%s names %d more scripts" % (name[:24], len(more)))
        queue.extend(more[:10])
    log("token hunt: %s" % "; ".join(hint[:6]))
    raise ValueError("no web token found (page %d bytes, %d scripts checked); Apple may have changed the site"
                     % (len(page), checked))


def _editorial(cid):
    url = "https://amp-api.music.apple.com/v1/catalog/us/albums/%s?extend=editorialVideo" % cid
    for attempt in (0, 1):
        if _token[0] is None:
            _token[0] = _fetch_token()
        try:
            body = _text(url, {"Authorization": "Bearer " + _token[0], "Origin": _WEB})
            ev = json.loads(body)["data"][0]["attributes"].get("editorialVideo") or {}
            log("album %s editorialVideo keys: %s" % (cid, sorted(ev) or "none"))
            return ev
        except Exception as e:
            if attempt or getattr(e, "code", 0) not in (401, 403):
                log("album %s editorial FAILED %s" % (cid, _err(e)))
                raise
            log("token rejected (%s), refetching" % e.code)
            _token[0] = None


def _master(ev, tall):
    keys = ("motionDetailTall", "motionTallVideo3x4") if tall else ("motionDetailSquare", "motionSquareVideo1x1")
    for k in keys:
        url = (ev.get(k) or {}).get("video")
        if url:
            log("master playlist (%s): %s" % ("tall" if tall else "square", url[:110]))
            return url
    log("no %s motion video in this album (keys %s)" % ("tall" if tall else "square", sorted(ev) or "none"))
    return None


def _mp4_url(master):
    """The H.264 variant closest above 720px wide, resolved to its single mp4 file."""
    lines = _text(master).splitlines()
    found = []
    for i, ln in enumerate(lines[:-1]):
        if ln.startswith("#EXT-X-STREAM-INF") and "avc1" in ln:
            m = re.search(r"RESOLUTION=(\d+)x(\d+)", ln)
            bw = re.search(r"[:,]BANDWIDTH=(\d+)", ln)
            if m:
                found.append((int(m.group(1)), int(bw.group(1)) if bw else 0, lines[i + 1].strip()))
    if not found:
        log("master playlist has no H.264 (avc1) variant")
        return None
    good = sorted(f for f in found if f[0] >= 720) or [max(found)]
    variant = urljoin(master, good[0][2])
    body = _text(variant)
    m = re.search(r'#EXT-X-MAP:URI="([^"]+)"', body)
    name = m.group(1) if m else next((x for x in body.splitlines() if x and not x.startswith("#")), None)
    if not name:
        log("variant playlist has no mp4 file")
    return urljoin(variant, name) if name else None


def _trim(folder):
    files = sorted((os.path.join(folder, n) for n in os.listdir(folder) if n.endswith(".mp4")),
                   key=os.path.getmtime, reverse=True)
    total = 0
    for p in files:
        total += os.path.getsize(p)
        if total > _MAX_CACHE:
            os.remove(p)


def _yandex(artist, title):
    """URL of the matching track's videoshot (a vertical looping mp4), or None."""
    q = urlencode({"text": "%s %s" % (artist, title), "type": "track", "page": 0})
    if time.time() < _Y_OFF[0]:
        log("Yandex skipped: it answered 451 (blocked here) recently")
        return None
    log("Yandex search")
    try:
        body = json.loads(_text("https://api.music.yandex.net/search?" + q))
    except HTTPError as e:
        if e.code in (451, 403):
            _Y_OFF[0] = time.time() + 6 * 3600
            log("Yandex is blocked from this network/region (HTTP %d); skipping it for 6 hours" % e.code)
            return None
        raise
    t, a = _norm(title), set(_norm(artist).split())
    for r in (((body.get("result") or {}).get("tracks") or {}).get("results") or []):
        url = r.get("backgroundVideoUri")
        names = " ".join(x.get("name") or "" for x in r.get("artists") or [])
        if url and _norm(r.get("title")) == t and a & set(_norm(names).split()):
            if url.startswith("//"):
                return "https:" + url
            return url if "://" in url else "https://" + url
    log("Yandex: no matching videoshot")
    return None


def _apple(artist, title, tall):
    for cid in _albums(artist, title):
        master = _master(_editorial(cid), tall)
        url = master and _mp4_url(master)
        if url:
            return url
    return None


def _cache_key(artist, title, tall):
    return hashlib.md5(("2|%s|%s|%d" % (_norm(artist), _norm(title), tall)).encode()).hexdigest()


def ready(folder, artist, title):
    """True when the lyrics page video is on disk: the tall one, or the square one when there is no tall."""
    if not artist or not title:
        return False
    tall = os.path.join(folder, _cache_key(artist, title, True))
    if os.path.exists(tall + ".mp4"):
        return True
    return (os.path.exists(tall + ".none")
            and os.path.exists(os.path.join(folder, _cache_key(artist, title, False) + ".mp4")))


def fetch(folder, artist, title, tall):
    """Path of the cached animated cover, or None when neither source has one.
    Raises when a source could not be asked, so the caller can say why."""
    log("lookup '%s - %s' (%s)" % (artist, title, "tall" if tall else "square"))
    if not artist or not title:
        log("missing artist or title")
        return None
    os.makedirs(folder, exist_ok=True)
    key = _cache_key(artist, title, tall)
    path, miss = os.path.join(folder, key + ".mp4"), os.path.join(folder, key + ".none")
    if os.path.exists(path):
        os.utime(path)
        log("cache hit: " + path)
        return path
    if os.path.exists(miss) and time.time() - os.path.getmtime(miss) < _MISS_TTL:
        log("cached MISS from an earlier lookup (retries after 7 days; clear the musicplus_motion cache folder to retry now)")
        return None
    errors = []
    for name, find in (("Yandex", lambda: _yandex(artist, title)), ("Apple", lambda: _apple(artist, title, tall))):
        try:
            url = find()
            if not url:
                log("%s: nothing found" % name)
                continue
            data = _get(url, limit=_MAX_FILE)
            if data[4:8] != b"ftyp":
                raise ValueError("not an mp4")
            with open(path + ".part", "wb") as f:
                f.write(data)
            os.replace(path + ".part", path)
            _trim(folder)
            log("%s: saved %d bytes" % (name, len(data)))
            return path
        except Exception as e:
            log("%s FAILED %s" % (name, _err(e)))
            errors.append("%s: %s" % (name, str(e)[:60]))
    if errors:
        raise IOError("; ".join(errors))
    open(miss, "w").close()
    log("no source has an animated cover for this song (remembered as a miss)")
    return None
