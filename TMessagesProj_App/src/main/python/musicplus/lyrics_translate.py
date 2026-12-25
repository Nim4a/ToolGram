"""Lyrics translation, always through ExteraGram's GoogleTranslator (via ChatTranslator).

Language options come from TranslatorUtils. Texts go out as a few parallel batches, only the lines that
are still missing are retried once, and lyrics already in the target language are detected and skipped.
"""
import itertools
import re
import threading
import traceback

from .compat import ArrayList, dynamic_proxy, find_class, jarray, jclass, run_on_ui_thread
from . import tgnet
from .safe import tolerated

CHUNK = 20           # texts per request
MAX_PAR = 4          # parallel requests at most (the chunk grows for very long lyrics)
_WAIT_S = 15.0       # per-request wait
_RETRY_S = 10.0      # wait for the retry of missing lines
_CACHE_MAX = 4000
_CACHE = {}
_TAG = -7340211
_TAGS = itertools.count()
_EXT = "com.exteragram.messenger.translator."
_POPUP = "com.exteragram.messenger.utils.ui.PopupUtils"

LANGS = (
    ("en", "English"), ("es", "Español"), ("fr", "Français"), ("de", "Deutsch"), ("it", "Italiano"),
    ("pt", "Português"), ("ru", "Русский"), ("uk", "Українська"), ("pl", "Polski"), ("nl", "Nederlands"),
    ("tr", "Türkçe"), ("ar", "العربية"), ("fa", "فارسی"), ("he", "עברית"), ("hi", "हिन्दी"),
    ("bn", "বাংলা"), ("ur", "اردو"), ("id", "Bahasa Indonesia"), ("ms", "Bahasa Melayu"), ("vi", "Tiếng Việt"),
    ("th", "ไทย"), ("ja", "日本語"), ("ko", "한국어"), ("zh-CN", "中文 (简体)"), ("zh-TW", "中文 (繁體)"),
    ("sv", "Svenska"), ("cs", "Čeština"), ("el", "Ελληνικά"), ("ro", "Română"), ("hu", "Magyar"),
    ("az", "Azərbaycanca"), ("kk", "Қазақша"),
)
_RTL = {"ar", "fa", "he", "ur", "ps", "sd", "ug", "yi", "ckb"}


def is_rtl_lang(code):
    return str(code or "").split("-")[0].lower() in _RTL


def _ext_utils():
    with tolerated():
        return tgnet.jc(_EXT + "TranslatorUtils")
    return None


def _array_size(values):
    try:
        return len(values)
    except Exception:
        try:
            return int(values.length)
        except Exception:
            return 0


def _array_get(values, index):
    try:
        return values[index]
    except Exception:
        return values.get(index)


def _exteragram_languages():
    """Return ExteraGram's provider-filtered target list, including its Follow App entry."""
    out = []
    with tolerated():
        tu = _ext_utils()
        if tu is None:
            return out
        titles = tu.getTargetLanguageTitles()
        for i in range(_array_size(titles)):
            code = str(tu.getTargetLanguageCodeByIndex(int(i)) or "")
            title = str(_array_get(titles, i) or "")
            if code and title:
                out.append((code, title))
    return out


def _telegram_languages():
    out = []
    with tolerated():
        TC = tgnet.jc("org.telegram.messenger.TranslateController")
        langs = TC.getLanguages()
        for i in range(int(langs.size())):
            language = langs.get(i)
            code = str(getattr(language, "code", "") or "")
            title = str(getattr(language, "ownDisplayName", "") or getattr(language, "displayName", "") or "")
            if code and title:
                out.append((code, title))
    return out


def languages():
    """Provider-compatible languages; older-client fallbacks are used only if ExteraGram APIs are absent."""
    return _exteragram_languages() or _telegram_languages() or list(LANGS)


def resolve(code):
    code = str(code or "")
    with tolerated():
        tu = _ext_utils()
        if tu is not None:
            resolved = str(tu.getResolvedTargetLanguageCode(code) or "")
            if resolved:
                return resolved
    if code in ("", "app", "auto"):
        with tolerated():
            locale = find_class("org.telegram.messenger.LocaleController").getInstance()
            return str(locale.getCurrentLocale().getLanguage())
        return "en"
    return code


def title_of(code):
    code = str(code or "")
    for language, title in languages():
        if language == code:
            return title
    for language, title in LANGS:
        if language == code:
            return title
    return str(code)


def show_native_language_picker(context, title, off_title, selected_code, on_select, on_off, on_error=None):
    """Show ExteraGram's own provider-aware language dialog and retain its listener."""
    try:
        tu = _ext_utils()
        if tu is None:
            return None
        native_titles = tu.getTargetLanguageTitles()
        count = _array_size(native_titles)
        if count <= 0:
            return None

        labels = [str(off_title)]
        labels.extend(str(_array_get(native_titles, i)) for i in range(count))
        items = jarray(jclass("java.lang.CharSequence"))(labels)

        selected = 0
        if selected_code:
            native_index = int(tu.getTargetLanguageIndexByCode(str(selected_code)))
            if native_index >= 0:
                selected = native_index + 1

        popup = tgnet.jc(_POPUP)
        listener_class = tgnet.jc(_POPUP + "$OnItemClickListener")

        class Click(dynamic_proxy(listener_class)):
            def __init__(self):
                super().__init__()

            def onClick(self, index):
                try:
                    index = int(index)
                    if index <= 0:
                        on_off()
                        return
                    code = tu.getTargetLanguageCodeByIndex(int(index - 1))
                    if code:
                        on_select(str(code))
                    else:
                        raise ValueError("empty language code for index %d" % index)
                except Exception:
                    if on_error is not None:
                        on_error(traceback.format_exc())

        listener = Click()
        popup.showDialog(items, str(title), int(selected), context, listener)
        return listener
    except Exception:
        return None


class Handle:
    def __init__(self):
        self.cancelled = False
        self._events, self._tags = [], []

    def watch(self, event, tag):
        self._events.append(event)
        self._tags.append(tag)
        if self.cancelled:
            event.set()

    def cancel(self):
        self.cancelled = True
        for event in list(self._events):
            event.set()
        with tolerated():
            chat_translator = tgnet.jc(_EXT + "ChatTranslator")
            for tag in list(self._tags) or [_TAG]:
                chat_translator.cancel(int(tag))


def translate_texts(texts, lang, callback):
    """Translate in the background and invoke callback(results, error) on the UI thread."""
    handle = Handle()
    texts = [str(text) if text is not None else "" for text in texts]
    resolved_lang = resolve(lang)

    def work():
        try:
            results, error = _run(texts, resolved_lang, handle)
        except Exception:
            results, error = [None] * len(texts), "TRANSLATE_EXCEPTION"
        if not handle.cancelled:
            run_on_ui_thread(lambda: None if handle.cancelled else callback(results, error))

    threading.Thread(target=work, daemon=True, name="MusicPlus-translate").start()
    return handle


def _base(code):
    return str(code or "").replace("_", "-").split("-")[0].lower()


def _has_letters(text):
    return any(ch.isalpha() for ch in text)


def _cache_put(lang, text, value):
    if len(_CACHE) >= _CACHE_MAX:
        for key in list(_CACHE)[:_CACHE_MAX // 4]:
            _CACHE.pop(key, None)
    _CACHE[(lang, text)] = value


def already_in(texts, lang):
    """True when the lyrics are already in the target language (Telegram's on-device language detector)."""
    try:
        detector = tgnet.jc("org.telegram.messenger.LanguageDetector")
        if not detector.hasSupport():
            return False
        ok_cls = tgnet.jc("org.telegram.messenger.LanguageDetector$StringCallback")
        fail_cls = tgnet.jc("org.telegram.messenger.LanguageDetector$ExceptionCallback")
        box, event = [], threading.Event()

        class Ok(dynamic_proxy(ok_cls)):
            def __init__(self):
                super().__init__()

            def run(self, value):
                box.append(str(value or ""))
                event.set()

        class Fail(dynamic_proxy(fail_cls)):
            def __init__(self):
                super().__init__()

            def run(self, error):
                event.set()

        detector.detectLanguage(" ".join(texts)[:600], Ok(), Fail())
        return bool(event.wait(2.0) and box and _base(box[0]) == _base(lang))
    except Exception:
        return False


def _request(texts, lang, translator, handle, wait_s):
    """One ChatTranslator batch. Returns (results, error)."""
    out = [None] * len(texts)
    done = threading.Event()
    error = [None]
    tag = _TAG - next(_TAGS) % 1000
    try:
        chat_translator = tgnet.jc(_EXT + "ChatTranslator")

        class Callback(dynamic_proxy(tgnet.jc(_EXT + "ChatTranslator$Callback"))):
            def __init__(self):
                super().__init__()

            def onResult(self, results, err):
                try:
                    size = int(results.size()) if results is not None else 0
                    for i in range(min(size, len(out))):
                        value = results.get(i)
                        out[i] = str(value) if value is not None and str(value).strip() else None
                    if err is not None:
                        error[0] = str(err)
                except Exception:
                    error[0] = "CHAT_TRANSLATOR_CALLBACK"
                finally:
                    done.set()

        handle.watch(done, tag)
        values = ArrayList()
        for text in texts:
            values.add(text)
        if translator is None:
            chat_translator.translate(int(tag), values, str(lang), Callback())
        else:
            chat_translator.translate(int(tag), values, str(lang), translator, Callback())
        if not done.wait(wait_s):
            error[0] = "TRANSLATION_TIMEOUT"
            with tolerated():
                chat_translator.cancel(int(tag))
    except Exception:
        error[0] = "CHAT_TRANSLATOR_EXCEPTION"
    return out, error[0]


def _translate(texts, lang, handle):
    """Parallel batches, then one retry of whatever is still missing."""
    translator = None
    with tolerated():
        translator = tgnet.jc(_EXT + "providers.GoogleTranslator").getInstance()
    out, errors = [None] * len(texts), []

    def one(indexes, wait_s):
        values, error = _request([texts[i] for i in indexes], lang, translator, handle, wait_s)
        for i, value in zip(indexes, values):
            if value is not None:
                out[i] = value
        if error:
            errors.append(error)

    def rounds(indexes, size, wait_s):
        batches = [indexes[s:s + size] for s in range(0, len(indexes), size)]
        workers = [threading.Thread(target=one, args=(b, wait_s), daemon=True) for b in batches[1:]]
        for worker in workers:
            worker.start()
        one(batches[0], wait_s)
        for worker in workers:
            worker.join()

    todo = list(range(len(texts)))
    rounds(todo, max(CHUNK, -(-len(todo) // MAX_PAR)), _WAIT_S)
    todo = [i for i, value in enumerate(out) if value is None]
    if todo and not handle.cancelled:
        rounds(todo, CHUNK, _RETRY_S)
    if any(value is None for value in out):
        return out, errors[-1] if errors else "NO_RESULT"
    return out, None


def _run(texts, lang, handle):
    results, pending = [None] * len(texts), []
    for index, text in enumerate(texts):
        if not _has_letters(text):          # blanks, music notes, "..." need no translation
            results[index] = text
        elif (lang, text) in _CACHE:
            results[index] = _CACHE[(lang, text)]
        else:
            pending.append(index)
    if not pending:
        return results, None

    source = [texts[index] for index in pending]
    if already_in(source, lang):            # nothing to do: the caller shows no translation lines
        for index in pending:
            results[index] = texts[index]
        return results, None

    translated, error = _translate(source, lang, handle)
    for index, value in zip(pending, translated):
        if value is not None:
            results[index] = value
            _cache_put(lang, texts[index], value)
    if any(value is None for value in results):
        return results, error or "NO_RESULT"
    return results, None
