import os
import sys
import types
import unittest


PYTHON_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "main", "python")
)
if PYTHON_ROOT not in sys.path:
    sys.path.insert(0, PYTHON_ROOT)


class FakeTextView:
    def __init__(self, text=""):
        self._text = text

    def getText(self):
        return self._text

    def setText(self, text):
        self._text = str(text)


class FakeCounterView:
    def __init__(self):
        self.vis = 0
        self.alpha = 1.0

    def getClass(self):
        return _FakeJavaClass("org.telegram.ui.Components.CounterView")

    def setVisibility(self, v):
        self.vis = int(v)

    def setAlpha(self, a):
        self.alpha = float(a)


class _FakeField:
    def __init__(self, name, ftype, value_getter, value_setter=None, static=False):
        self._name = name
        self._ftype = ftype
        self._getter = value_getter
        self._setter = value_setter
        self._static = static

    def getName(self):
        return self._name

    def getType(self):
        return _FakeJavaClass(self._ftype)

    def getModifiers(self):
        return 8 if self._static else 0

    def setAccessible(self, flag):
        pass

    def get(self, obj):
        return self._getter(obj)

    def set(self, obj, val):
        if self._setter:
            self._setter(obj, val)


class _FakeMethod:
    def __init__(self, name, param_types=(), ret_type="void", fn=None):
        self._name = name
        self._param_types = list(param_types)
        self._ret_type = ret_type
        self._fn = fn

    def getName(self):
        return self._name

    def getParameterCount(self):
        return len(self._param_types)

    def getParameterTypes(self):
        return [_FakeJavaClass(t) for t in self._param_types]

    def getReturnType(self):
        return _FakeJavaClass(self._ret_type)

    def setAccessible(self, flag):
        pass

    def invoke(self, obj, *args):
        if self._fn is not None:
            return self._fn(obj, *args)
        fn = getattr(obj, self._name)
        return fn(*args)

    def toString(self):
        return f"{self._ret_type} {self._name}({','.join(self._param_types)})"


class _FakeJavaClass:
    def __init__(self, name, methods=(), fields=(), enum_consts=(), component=None, super_cls=None):
        self._name = name
        self._methods = list(methods)
        self._fields = list(fields)
        self._enum_consts = list(enum_consts)
        self._component = component
        self._super = super_cls

    def getName(self):
        return self._name

    def getSimpleName(self):
        return self._name.rsplit(".", 1)[-1].rsplit("$", 1)[-1]

    def getDeclaredMethods(self):
        return list(self._methods)

    def getMethods(self):
        return list(self._methods)

    def getDeclaredFields(self):
        return list(self._fields)

    def getDeclaredField(self, name):
        for f in self._fields:
            if f.getName() == name:
                return f
        raise AttributeError(name)

    def getEnumConstants(self):
        return list(self._enum_consts)

    def getSuperclass(self):
        return self._super

    def getComponentType(self):
        return _FakeJavaClass(self._component or "java.lang.Object")

    def isInstance(self, obj):
        if obj is None:
            return False
        if self._name == "android.view.View":
            return isinstance(obj, (FakeGlassTabView, FakeTextView, FakeCounterView))
        if self._name == "android.view.ViewGroup":
            return isinstance(obj, FakeGlassTabView)
        if self._name == "android.widget.TextView":
            return isinstance(obj, FakeTextView)
        if self._name == "org.telegram.ui.MainTabsActivity":
            return isinstance(obj, FakeMainTabsActivity)
        if self._name == "org.telegram.ui.Components.glass.GlassTabView":
            return isinstance(obj, FakeGlassTabView)
        if self._name == "org.telegram.ui.CallLogActivity":
            return isinstance(obj, FakeCallLogFragment)
        return False


class _TabAnimationVal:
    def __init__(self, name):
        self._name = name

    def name(self):
        return self._name


TAB_ANIMATIONS = [
    _TabAnimationVal(n)
    for n in ("CHATS", "CONTACTS", "CALLS", "SETTINGS", "PROFILE", "NEWS", "MUSIC")
]


class FakeGlassTabView:
    class_ = None

    def __init__(self, ctx, rp, anim, title_res, label=None):
        self._ctx = ctx
        self._rp = rp
        self.tab_animation = anim
        self.title_res = title_res
        self._label = label if label is not None else f"res:{title_res}"
        self.text_view = FakeTextView(self._label)
        self.counter_view = FakeCounterView()
        self._vis = 0
        self._alpha = 1.0
        self._cd = ""
        self._selected = False
        self._gesture = 0.0
        self._clickable = True
        self._click_listener = None
        self.mListenerInfo = types.SimpleNamespace(mOnClickListener=None)

    def getClass(self):
        return _CLS_GTV

    def getContext(self):
        return self._ctx

    def getChildCount(self):
        return 2

    def getChildAt(self, idx):
        return self.text_view if idx == 0 else self.counter_view

    def setText(self, text):
        self._label = str(text)
        self.text_view.setText(self._label)

    def setTabAnimation(self, anim):
        self.tab_animation = anim

    def setVisibility(self, v):
        self._vis = int(v)

    def getVisibility(self):
        return self._vis

    def setAlpha(self, a):
        self._alpha = float(a)

    def getAlpha(self):
        return self._alpha

    def setContentDescription(self, d):
        self._cd = str(d)

    def getContentDescription(self):
        return self._cd

    def setSelected(self, selected, animated=False):
        self._selected = bool(selected)

    def setGestureSelectedOverride(self, value, allow):
        self._gesture = float(value)

    def setClickable(self, clickable):
        self._clickable = bool(clickable)

    def setOnClickListener(self, listener):
        self._click_listener = listener
        self.mListenerInfo.mOnClickListener = listener

    def performClick(self):
        if self._click_listener is not None:
            self._click_listener.onClick(self)

    def invalidate(self):
        pass

    @classmethod
    def createMainTab(cls, ctx, rp, anim, title_res):
        if title_res == 0:
            label = "LOC_ERR:null"
        else:
            label = FakeLocaleController.getString(title_res)
        return cls(ctx, rp, anim, title_res, label=label)

    @classmethod
    def createAvatar(cls, ctx, rp, account, title_res):
        return cls(ctx, rp, None, title_res, label="Profile")


class FakeTabsView:
    def __init__(self):
        self._children = []
        self.fillAvailableWidth = False
        self.maxWidthPx = 0

    def getClass(self):
        return _FakeJavaClass(
            "org.telegram.ui.MainTabsLayout",
            methods=[
                _FakeMethod("setViewVisible", ["android.view.View", "boolean", "boolean"]),
                _FakeMethod("addTabToIgnoreClick", ["android.view.View"]),
            ],
        )

    def getChildCount(self):
        return len(self._children)

    def getChildAt(self, i):
        return self._children[i]

    def indexOfChild(self, v):
        try:
            return self._children.index(v)
        except ValueError:
            return -1

    def addView(self, v, idx=None):
        if v in self._children:
            self._children.remove(v)
        if idx is None or idx >= len(self._children):
            self._children.append(v)
        else:
            self._children.insert(max(0, int(idx)), v)

    def removeView(self, v):
        if v in self._children:
            self._children.remove(v)

    def setViewVisible(self, v, visible, animated):
        v.setVisibility(0 if visible else 8)
        v.setAlpha(1.0 if visible else 0.0)

    def addTabToIgnoreClick(self, v):
        pass

    def setMaxWidth(self, w):
        self.maxWidthPx = int(w)

    def requestLayout(self):
        pass

    def invalidate(self):
        pass


class FakeSparseArray:
    def __init__(self):
        self._data = {}

    def put(self, k, v):
        self._data[int(k)] = v

    def get(self, k):
        return self._data.get(int(k))

    def remove(self, k):
        self._data.pop(int(k), None)

    def size(self):
        return len(self._data)

    def keyAt(self, i):
        return sorted(self._data.keys())[i]

    def valueAt(self, i):
        return self._data[self.keyAt(i)]


class FakeViewPager:
    def __init__(self, activity):
        self._act = activity
        self._pos = 0
        self.adapter = object()

    def getClass(self):
        return _FakeJavaClass("org.telegram.ui.Components.ViewPagerFixed")

    def getCurrentPosition(self):
        return self._pos

    def scrollToPosition(self, pos):
        self._pos = int(pos)
        if self._act.fragmentsArr.get(self._pos) is None:
            self._act.fragmentsArr.put(self._pos, self._act.createBaseFragmentAt(self._pos))

    def isManualScrolling(self):
        return False

    def isTouch(self):
        return False


class FakeFragment:
    def __init__(self, kind):
        self.kind = kind

    def equals(self, other):
        return self is other

    def getClass(self):
        return _FakeJavaClass(f"org.telegram.ui.{self.kind}")


class FakeCallLogFragment(FakeFragment):
    def __init__(self, args=None):
        super().__init__("CallLogActivity")
        self.args = args
        self.actionBar = types.SimpleNamespace(setVisibility=lambda _v: None)


class FakeResources:
    def __init__(self, shrink_strings=True):
        self._shrink_strings = shrink_strings

    def getIdentifier(self, name, deftype, pkg):
        if deftype == "string" and self._shrink_strings:
            return 0
        if deftype == "string":
            return FakeRString.IDS.get(name, 0)
        if deftype == "drawable" and name == "files_music":
            return 0x7F080166
        return 0


class FakeContext:
    def __init__(self, shrink_strings=True):
        self._res = FakeResources(shrink_strings=shrink_strings)

    def getResources(self):
        return self._res

    def getPackageName(self):
        return "ir.toolgram.app"

    def getString(self, rid):
        if self._res._shrink_strings:
            raise RuntimeError(f"Resources$NotFoundException: String resource ID #0x{rid:x}")
        return FakeLocaleController.getString(rid)


class FakeRString:
    IDS = {
        "MainTabsChats": 0x7F130101,
        "MainTabsContacts": 0x7F130102,
        "MainTabsSettings": 0x7F130103,
        "MainTabsCalls": 0x7F130104,
        "NewsTitle": 0x7F130105,
        "Contacts": 0x7F130106,
        "Settings": 0x7F130107,
        "Calls": 0x7F130108,
    }
    MainTabsChats = 0x7F130101
    MainTabsContacts = 0x7F130102
    MainTabsSettings = 0x7F130103
    MainTabsCalls = 0x7F130104
    NewsTitle = 0x7F130105
    Contacts = 0x7F130106
    Settings = 0x7F130107
    Calls = 0x7F130108


class FakeLocaleController:
    BY_NAME = {
        "MainTabsChats": "Chats",
        "MainTabsContacts": "Contacts",
        "MainTabsSettings": "Settings",
        "MainTabsCalls": "Calls",
        "NewsTitle": "News",
        "Contacts": "Contacts",
        "Settings": "Settings",
        "Calls": "Calls",
    }
    BY_ID = {FakeRString.IDS[k]: v for k, v in BY_NAME.items()}

    @classmethod
    def getString(cls, arg1, arg2=None):
        if arg2 is not None:
            name = arg1
            rid = int(arg2)
            if name in cls.BY_NAME:
                return cls.BY_NAME[name]
            return cls.BY_ID.get(rid, f"LOC_ERR:{name}")
        if isinstance(arg1, int):
            return cls.BY_ID.get(arg1, "LOC_ERR:null")
        return cls.BY_NAME.get(str(arg1), f"LOC_ERR:{arg1}")


class FakeMainTabsActivity:
    """Faithful simulation of Telegram 13.4.6 MainTabsActivity."""
    INDEX_CHATS = 0
    INDEX_NEWS = 1
    INDEX_CONTACTS = 2
    INDEX_SETTINGS = 3
    INDEX_CALLS = 4
    INDEX_PROFILE = 5
    TABS_ORDER = (1, 0, 2, 3, 4, 5)  # INDEX_NEWS, INDEX_CHATS, INDEX_CONTACTS, INDEX_SETTINGS, INDEX_CALLS, INDEX_PROFILE
    POSITION_CALLS_OR_SETTINGS = 2
    POSITION_PROFILE = 3

    def __init__(self, news_tab_shown=True, calls_tab_shown=False, shrink_strings=True):
        self._ctx = FakeContext(shrink_strings=shrink_strings)
        self.resourceProvider = object()
        self.newsTabShown = bool(news_tab_shown)
        self.callsTabShown = bool(calls_tab_shown)
        self.tabsView = FakeTabsView()
        self.viewPager = FakeViewPager(self)
        self.fragmentsArr = FakeSparseArray()
        self._create_hook = None
        self._select_hook_before = None
        self._select_hook_after = None
        self._dialogs = FakeFragment("DialogsActivity")

        specs = [
            ("CHATS", "MainTabsChats"),
            ("NEWS", "NewsTitle"),
            ("CONTACTS", "MainTabsContacts"),
            ("SETTINGS", "MainTabsSettings"),
            ("CALLS", "MainTabsCalls"),
            ("PROFILE", "MainTabsChats"),
        ]
        self.tabs = []
        for i, (anim_name, str_key) in enumerate(specs):
            anim = next(a for a in TAB_ANIMATIONS if a.name() == anim_name)
            label = "Profile" if i == 5 else FakeLocaleController.BY_NAME[str_key]
            t = FakeGlassTabView(self._ctx, self.resourceProvider, anim, FakeRString.IDS[str_key], label=label)
            t.setOnClickListener(self._stock_listener(i))
            self.tabs.append(t)

        for idx in self.TABS_ORDER:
            self.tabsView.addView(self.tabs[idx])

        self._apply_optional_visibility()
        self.viewPager._pos = self.getStartPosition()
        self.fragmentsArr.put(self.positionChats(), self._dialogs)

    def _stock_listener(self, tab_idx):
        act = self
        class _L:
            def onClick(self, _v):
                pos = act.indexToPosition(tab_idx)
                act.selectTab(pos, True)
                act.viewPager.scrollToPosition(pos)
        return _L()

    def _apply_optional_visibility(self):
        self.tabsView.setViewVisible(self.tabs[self.INDEX_NEWS], self.newsTabShown, False)
        self.tabsView.setViewVisible(self.tabs[self.INDEX_CONTACTS], not self.newsTabShown, False)
        self.tabsView.setViewVisible(self.tabs[self.INDEX_CALLS], self.callsTabShown, False)
        self.tabsView.setViewVisible(self.tabs[self.INDEX_SETTINGS], not self.callsTabShown, False)

    def set_tab_flags(self, news_tab_shown, calls_tab_shown):
        old_news = self.newsTabShown
        self.newsTabShown = bool(news_tab_shown)
        self.callsTabShown = bool(calls_tab_shown)
        self._apply_optional_visibility()
        if old_news != self.newsTabShown:
            f0 = self.fragmentsArr.get(0)
            f1 = self.fragmentsArr.get(1)
            self.fragmentsArr.remove(0)
            self.fragmentsArr.remove(1)
            if f0 is not None:
                self.fragmentsArr.put(1, f0)
            if f1 is not None:
                self.fragmentsArr.put(0, f1)

    def getContext(self):
        return self._ctx

    def getClass(self):
        return _CLS_MT

    def getResourceProvider(self):
        return self.resourceProvider

    def getFragmentsCount(self):
        return 4

    def getDialogsActivity(self):
        return self._dialogs

    def positionChats(self):
        return 1 if self.newsTabShown else 0

    def positionNewsOrContacts(self):
        return 0 if self.newsTabShown else 1

    def getStartPosition(self):
        return self.positionChats()

    def indexToPosition(self, index):
        if index == self.INDEX_CHATS:
            return self.positionChats()
        if index == self.INDEX_NEWS:
            return self.positionNewsOrContacts()
        if index == self.INDEX_CONTACTS:
            return self.positionNewsOrContacts()
        if index == self.INDEX_SETTINGS:
            return self.POSITION_CALLS_OR_SETTINGS
        if index == self.INDEX_CALLS:
            return self.POSITION_CALLS_OR_SETTINGS
        if index == self.INDEX_PROFILE:
            return self.POSITION_PROFILE
        return -1

    def createBaseFragmentAt(self, pos):
        if self._create_hook is not None:
            res = self._create_hook(self, pos)
            if res is not None:
                return res
        pos = int(pos)
        if pos == self.positionChats():
            return self._dialogs
        if pos == self.positionNewsOrContacts():
            return FakeFragment("NewsActivity" if self.newsTabShown else "ContactsActivity")
        if pos == self.POSITION_CALLS_OR_SETTINGS:
            return FakeFragment("CallLogActivity" if self.callsTabShown else "SettingsActivity")
        if pos == self.POSITION_PROFILE:
            return FakeFragment("ProfileActivity")
        return FakeFragment("Empty")

    def dropFragmentAtPosition(self, pos):
        self.fragmentsArr.remove(pos)

    def checkFragmentsVisibility(self):
        cur = self.viewPager.getCurrentPosition()
        if self.fragmentsArr.get(cur) is None:
            self.fragmentsArr.put(cur, self.createBaseFragmentAt(cur))

    def selectTab(self, pos, animated):
        for i in range(len(self.tabs)):
            self.tabs[i].setSelected(self.indexToPosition(i) == int(pos), animated)

    def checkContactsTabBadge(self):
        pass

    def checkUnreadCount(self, animated):
        pass


_CLS_GTV_ANIM = _FakeJavaClass(
    "org.telegram.ui.Components.glass.GlassTabView$TabAnimation",
    enum_consts=TAB_ANIMATIONS,
)
_CLS_GTV = _FakeJavaClass(
    "org.telegram.ui.Components.glass.GlassTabView",
    methods=[
        _FakeMethod("createMainTab", ["android.content.Context", "java.lang.Object", "TabAnimation", "int"], "GlassTabView"),
        _FakeMethod("createAvatar", ["android.content.Context", "java.lang.Object", "int", "int"], "GlassTabView"),
        _FakeMethod("setTabAnimation", ["org.telegram.ui.Components.glass.GlassTabView$TabAnimation"], "void"),
    ],
    fields=[
        _FakeField("tabAnimation", "org.telegram.ui.Components.glass.GlassTabView$TabAnimation", lambda o: o.tab_animation, lambda o, v: setattr(o, "tab_animation", v)),
    ],
)
FakeGlassTabView.class_ = _CLS_GTV
_CLS_MT = _FakeJavaClass(
    "org.telegram.ui.MainTabsActivity",
    methods=[
        _FakeMethod("getFragmentsCount", [], "int"),
        _FakeMethod("getDialogsActivity", [], "org.telegram.ui.DialogsActivity"),
        _FakeMethod("createBaseFragmentAt", ["int"], "org.telegram.ui.ActionBar.BaseFragment"),
        _FakeMethod("selectTab", ["int", "boolean"], "void"),
        _FakeMethod("indexToPosition", ["int"], "int"),
        _FakeMethod("positionChats", [], "int"),
        _FakeMethod("positionNewsOrContacts", [], "int"),
        _FakeMethod("getStartPosition", [], "int"),
        _FakeMethod("checkContactsTabBadge", [], "void"),
        _FakeMethod("checkUnreadCount", ["boolean"], "void"),
        _FakeMethod("checkUi_optionalTabsVisible", ["boolean"], "void"),
    ],
    fields=[
        _FakeField("tabs", "[Lorg.telegram.ui.Components.glass.GlassTabView;", lambda o: o.tabs),
    ],
)


_ACTIVE_ACT = [None]


def _install_fake_env():
    # Stub elyx
    elyx = types.ModuleType("elyx")
    elyx.strings = lambda k, *a: f"{k}:{a}" if a else str(k)
    sys.modules["elyx"] = elyx

    # Stub musicplus package without executing real musicplus/__init__.py
    pkg = types.ModuleType("musicplus")
    pkg.__path__ = [os.path.join(PYTHON_ROOT, "musicplus")]
    sys.modules["musicplus"] = pkg

    # Stub musicplus.safe
    safe = types.ModuleType("musicplus.safe")
    class _Tol:
        def __enter__(self): return self
        def __exit__(self, *a): return True
    safe.tolerated = lambda *a, **kw: _Tol()
    sys.modules["musicplus.safe"] = safe

    # Stub musicplus.compat
    compat = types.ModuleType("musicplus.compat")
    class MethodHook:
        pass
    compat.MethodHook = MethodHook
    def dynamic_proxy(iface):
        class _P:
            def __init__(self, *a, **kw):
                pass
        return _P
    compat.dynamic_proxy = dynamic_proxy
    compat.jarray = lambda _cls: (lambda lst: list(lst))
    compat.jint = lambda x: int(x)
    compat.jfloat = lambda x: float(x)
    compat.run_on_ui_thread = lambda fn, delay=0: None
    compat.get_last_fragment = lambda: None

    class _LA:
        @property
        def instance(self):
            act = _ACTIVE_ACT[0]
            if act is None:
                return None
            stack = [act]
            st = types.SimpleNamespace(size=lambda: len(stack), get=lambda i: stack[i])
            return types.SimpleNamespace(getActionBarLayout=lambda: types.SimpleNamespace(getFragmentStack=lambda: st))
        @property
        def mainFragmentsStack(self):
            act = _ACTIVE_ACT[0]
            stack = [act] if act is not None else []
            return types.SimpleNamespace(size=lambda: len(stack), get=lambda i: stack[i])

    _LA_INST = _LA()

    class _JBundle(dict):
        def putBoolean(self, k, v):
            self[k] = bool(v)

    class _OnClickIface:
        pass

    class _WeakRef:
        def __init__(self, x):
            self._x = x
        def get(self):
            return self._x

    _UC = types.SimpleNamespace(
        selectedAccount=0,
        getInstance=lambda _a: types.SimpleNamespace(getCurrentUser=lambda: None),
    )

    _CLASSES = {
        "org.telegram.ui.LaunchActivity": _LA_INST,
        "org.telegram.ui.DialogsActivity": types.SimpleNamespace(MAIN_TABS_MARGIN=8),
        "org.telegram.messenger.AndroidUtilities": types.SimpleNamespace(dp=lambda x: int(x * 3)),
        "org.telegram.ui.Components.glass.GlassTabView": FakeGlassTabView,
        "org.telegram.messenger.R$string": FakeRString,
        "org.telegram.messenger.LocaleController": FakeLocaleController,
        "org.telegram.messenger.UserConfig": _UC,
        "org.telegram.ui.CallLogActivity": FakeCallLogFragment,
        "android.os.Bundle": _JBundle,
        "android.view.View$OnClickListener": _OnClickIface,
        "java.lang.ref.WeakReference": _WeakRef,
    }
    compat.jclass = lambda name: _CLASSES[name]
    sys.modules["musicplus.compat"] = compat

    # Stub musicplus.reflect
    reflect = types.ModuleType("musicplus.reflect")
    _REF_MAP = {
        "org.telegram.ui.MainTabsActivity": _CLS_MT,
        "org.telegram.ui.Components.glass.GlassTabView": _CLS_GTV,
        "org.telegram.ui.Components.glass.GlassTabView$TabAnimation": _CLS_GTV_ANIM,
        "org.telegram.ui.CallLogActivity": _FakeJavaClass("org.telegram.ui.CallLogActivity"),
        "android.view.View": _FakeJavaClass("android.view.View"),
        "android.view.ViewGroup": _FakeJavaClass("android.view.ViewGroup"),
        "android.widget.TextView": _FakeJavaClass("android.widget.TextView"),
        "org.telegram.messenger.LocaleController": FakeLocaleController,
    }
    reflect.jcls = lambda name: _REF_MAP.get(name)
    reflect.field = lambda obj, name: getattr(obj, name)
    def _invoke(obj, name, *args):
        if name == "createBaseFragmentAt" and isinstance(obj, FakeMainTabsActivity):
            # Bypass create hook if called from _h_create re-entry
            saved = obj._create_hook
            obj._create_hook = None
            try:
                return obj.createBaseFragmentAt(*args)
            finally:
                obj._create_hook = saved
        return getattr(obj, name)(*args)
    reflect.invoke = _invoke
    reflect.identity_hash = lambda obj: id(obj)
    # Mirror Chaquopy strictly: reflect.jcls("LocaleController") returns java.lang.Class, NOT wrapper with static methods!
    _REF_MAP["org.telegram.messenger.LocaleController"] = _FakeJavaClass(
        "org.telegram.messenger.LocaleController",
        methods=[_FakeMethod("getString", ["java.lang.String", "int"], "java.lang.String")],
    )
    sys.modules["musicplus.reflect"] = reflect

    # Stub dependencies for tab_sheet
    for modname in ("musicplus.android", "musicplus.editor", "musicplus.native_sheets"):
        m = types.ModuleType(modname)
        m._mix = lambda a, b, t=0.5: a
        m._proxy = lambda *a, **kw: None
        m._QueueEditor = object
        m._NativeSheet = object
        sys.modules[modname] = m


_install_fake_env()
from musicplus import tabs, tab_sheet  # noqa: E402


class _FakePlugin:
    def __init__(self, tab_style=1, tab_index=""):
        self._tab_style_val = tab_style
        self._tab_index_val = tab_index

    def _tab_style(self):
        return self._tab_style_val

    def get_setting(self, key, default=None):
        if key == "tab_index":
            return self._tab_index_val
        return default

    def hook_method(self, *args, **kwargs):
        return ("hook", args, kwargs)

    def hook_all_methods(self, *args, **kwargs):
        return []

    def unhook_method(self, _h):
        pass

    def _update_schedule(self):
        pass

    def _bulletin(self, *a, **kw):
        pass


class _HookParam:
    def __init__(self, this_obj, args=(), result=None):
        self.thisObject = this_obj
        self.args = list(args)
        self._result = result

    def getResult(self):
        return self._result

    def setResult(self, r):
        self._result = r


class Tabs1346ReleaseTests(unittest.TestCase):
    def tearDown(self):
        _ACTIVE_ACT[0] = None

    def _wire_create_hook(self, act, inj):
        def on_create(_a, p):
            param = _HookParam(act, [p])
            inj._h_create(param)
            return param.getResult()
        act._create_hook = on_create

    def _make_replace_injector(self, act, target="contacts"):
        inj = tabs._TabInjector(_FakePlugin(tab_style=1), mode="replace", target=target)
        inj._hooked = True
        inj.hook_report["createBaseFragmentAt"] = True
        inj._entries["smart_music_queue"] = tabs._Entry(
            {"id": "smart_music_queue", "title_key": "music", "icon": "MUSIC"}, 1
        )
        self._wire_create_hook(act, inj)
        return inj

    def test_host_feed_tab_on_and_slot_on_1346_news_enabled(self):
        act = FakeMainTabsActivity(news_tab_shown=True, shrink_strings=True)
        _ACTIVE_ACT[0] = act
        self.assertTrue(tabs.host_feed_tab_on())
        self.assertIs(tabs.host_has_slot(act), True)

    def test_host_feed_tab_on_false_when_news_disabled(self):
        act = FakeMainTabsActivity(news_tab_shown=False, shrink_strings=True)
        _ACTIVE_ACT[0] = act
        self.assertFalse(tabs.host_feed_tab_on())
        self.assertIs(tabs.host_has_slot(act), True)

    def test_replace_contacts_with_news_enabled_keeps_chats_intact(self):
        """
        Reproduces the user's exact symptom on 13.4.6 Release:
        When newsTabShown=True and shrinkResources=True, replace(contacts) MUST replace
        News (tabs[1], position 0) and MUST NOT replace Chats (tabs[0], position 1).
        """
        act = FakeMainTabsActivity(news_tab_shown=True, shrink_strings=True)
        _ACTIVE_ACT[0] = act
        inj = self._make_replace_injector(act, target="contacts")

        # Simulate initial apply + resume convergence (what failed on device)
        inj._apply_replace(act)
        inj._converge_replace(act)
        inj._apply_replace(act)

        # Chats tab (tabs[0]) must stay "Chats" at position 1 and open DialogsActivity!
        self.assertEqual(inj._cidx, act.INDEX_NEWS)
        self.assertEqual(inj._cpos, 0)
        self.assertEqual(act.tabs[act.INDEX_CHATS].text_view.getText(), "Chats")
        self.assertEqual(act.tabs[act.INDEX_CHATS].tab_animation.name(), "CHATS")
        self.assertEqual(act.tabs[act.INDEX_NEWS].text_view.getText(), "music")
        self.assertEqual(act.tabs[act.INDEX_NEWS].tab_animation.name(), "MUSIC")

        # Tapping Chats opens DialogsActivity; tapping News-slot opens Music (CallLogActivity)
        act.tabs[act.INDEX_CHATS].performClick()
        self.assertEqual(act.viewPager.getCurrentPosition(), 1)
        self.assertEqual(act.fragmentsArr.get(1).kind, "DialogsActivity")

        act.tabs[act.INDEX_NEWS].performClick()
        self.assertEqual(act.viewPager.getCurrentPosition(), 0)
        self.assertEqual(act.fragmentsArr.get(0).kind, "CallLogActivity")

    def test_replace_contacts_with_news_disabled_replaces_contacts_and_keeps_chats(self):
        act = FakeMainTabsActivity(news_tab_shown=False, shrink_strings=True)
        _ACTIVE_ACT[0] = act
        inj = self._make_replace_injector(act, target="contacts")

        inj._apply_replace(act)
        inj._converge_replace(act)

        self.assertEqual(inj._cidx, act.INDEX_CONTACTS)
        self.assertEqual(inj._cpos, 1)
        self.assertEqual(act.tabs[act.INDEX_CHATS].text_view.getText(), "Chats")
        self.assertEqual(act.tabs[act.INDEX_CONTACTS].text_view.getText(), "music")

        act.tabs[act.INDEX_CHATS].performClick()
        self.assertEqual(act.fragmentsArr.get(0).kind, "DialogsActivity")
        act.tabs[act.INDEX_CONTACTS].performClick()
        self.assertEqual(act.fragmentsArr.get(1).kind, "CallLogActivity")

    def test_replace_settings_targets_settings_or_calls_on_1346_release(self):
        act = FakeMainTabsActivity(news_tab_shown=True, calls_tab_shown=False, shrink_strings=True)
        _ACTIVE_ACT[0] = act
        inj = self._make_replace_injector(act, target="settings")

        inj._apply_replace(act)
        inj._converge_replace(act)

        self.assertEqual(inj._cidx, act.INDEX_SETTINGS)
        self.assertEqual(inj._cpos, 2)
        self.assertEqual(act.tabs[act.INDEX_CHATS].text_view.getText(), "Chats")
        self.assertEqual(act.tabs[act.INDEX_SETTINGS].text_view.getText(), "music")

    def test_replace_settings_targets_calls_when_calls_tab_shown(self):
        act = FakeMainTabsActivity(news_tab_shown=False, calls_tab_shown=True, shrink_strings=True)
        _ACTIVE_ACT[0] = act
        inj = self._make_replace_injector(act, target="settings")

        inj._apply_replace(act)
        inj._converge_replace(act)

        self.assertEqual(inj._cidx, act.INDEX_CALLS)
        self.assertEqual(inj._cpos, 2)
        self.assertEqual(act.tabs[act.INDEX_CALLS].text_view.getText(), "music")
        self.assertEqual(act.tabs[act.INDEX_CHATS].text_view.getText(), "Chats")
        self.assertEqual(act.tabs[act.INDEX_CONTACTS].text_view.getText(), "Contacts")

    def test_dynamic_news_toggle_moves_music_and_restores_chats(self):
        act = FakeMainTabsActivity(news_tab_shown=False, shrink_strings=True)
        _ACTIVE_ACT[0] = act
        inj = self._make_replace_injector(act, target="contacts")

        inj._apply_replace(act)
        inj._converge_replace(act)
        self.assertEqual(inj._cidx, act.INDEX_CONTACTS)
        self.assertEqual(inj._cpos, 1)

        # Now News toggles ON dynamically
        act.set_tab_flags(news_tab_shown=True, calls_tab_shown=False)
        inj._converge_replace(act)
        self.assertEqual(inj._cidx, act.INDEX_NEWS)
        self.assertEqual(inj._cpos, 0)
        self.assertEqual(act.tabs[act.INDEX_CONTACTS].text_view.getText(), "Contacts")
        self.assertEqual(act.tabs[act.INDEX_CHATS].text_view.getText(), "Chats")
        self.assertEqual(act.tabs[act.INDEX_NEWS].text_view.getText(), "music")

    def test_stock_pages_in_add_mode_preserves_news_and_chats_positions(self):
        """When newsTabShown=True, indexToPosition(INDEX_CHATS)=1 and indexToPosition(INDEX_NEWS)=0."""
        act = FakeMainTabsActivity(news_tab_shown=True, shrink_strings=True)
        _ACTIVE_ACT[0] = act
        inj = tabs._TabInjector(_FakePlugin(tab_style=2), mode="add", target="contacts")
        inj._base = 4
        mapping = inj._stock_pages(act, fresh=True)
        self.assertEqual(mapping[act.INDEX_NEWS], 0)
        self.assertEqual(mapping[act.INDEX_CHATS], 1)
        self.assertIsNone(mapping[act.INDEX_CONTACTS])
        self.assertEqual(mapping[act.INDEX_SETTINGS], 2)
        self.assertIsNone(mapping[act.INDEX_CALLS])
        self.assertEqual(mapping[act.INDEX_PROFILE], 3)

    def test_add_mode_clicks_with_news_enabled_open_correct_pages(self):
        act = FakeMainTabsActivity(news_tab_shown=True, shrink_strings=True)
        _ACTIVE_ACT[0] = act
        inj = tabs._TabInjector(_FakePlugin(tab_style=2), mode="add", target="contacts")
        inj._hooked = True
        inj._entries["smart_music_queue"] = tabs._Entry(
            {"id": "smart_music_queue", "title_key": "music", "icon": "MUSIC", "index": 2}, 1
        )
        self._wire_create_hook(act, inj)

        inj._inject(act)

        # Layout is: [News(0), Music(1), Chats(2), Settings(3), Profile(4)]
        # Tapping Chats (tabs[0]) must open ViewPager page 2 (DialogsActivity), NOT News!
        act.tabs[act.INDEX_CHATS].performClick()
        self.assertEqual(act.viewPager.getCurrentPosition(), 2)
        self.assertEqual(act.fragmentsArr.get(2).kind, "DialogsActivity")

        # Tapping News (tabs[1]) must open page 0 (NewsActivity)
        act.tabs[act.INDEX_NEWS].performClick()
        self.assertEqual(act.viewPager.getCurrentPosition(), 0)
        self.assertEqual(act.fragmentsArr.get(0).kind, "NewsActivity")

        # Tapping injected Music tab must open page 1 (CallLogActivity), NOT stale DialogsActivity!
        music_view = inj._entries["smart_music_queue"].view
        music_view.performClick()
        self.assertEqual(act.viewPager.getCurrentPosition(), 1)
        self.assertEqual(act.fragmentsArr.get(1).kind, "CallLogActivity")

        # open_chats_search from Music tab must navigate back to Chats page (2), NOT Settings (3)!
        inj.open_chats_search("Younger Brother", 0)
        self.assertEqual(act.viewPager.getCurrentPosition(), 2)
        self.assertEqual(act.fragmentsArr.get(2).kind, "DialogsActivity")

    def test_str_text_and_stock_pages_fallbacks_work_under_chaquopy_and_animation(self):
        act = FakeMainTabsActivity(news_tab_shown=True, shrink_strings=True)
        _ACTIVE_ACT[0] = act

        # Chaquopy jclass(LocaleController).getString works even when reflect.jcls returns java.lang.Class
        self.assertEqual(tabs._str_text(act.getContext(), "NewsTitle"), "News")
        self.assertEqual(tabs._str_text(act.getContext(), "MainTabsContacts"), "Contacts")

        # During animated transition (e.g., Contacts still fading out with alpha > 0.05 so len(vis) == 5 != 4),
        # _stock_pages must still map visible tabs accurately via indexToPosition() and fallback indexOfChild().
        act.tabs[act.INDEX_CONTACTS].setVisibility(0)
        act.tabs[act.INDEX_CONTACTS].setAlpha(0.5)
        inj = tabs._TabInjector(_FakePlugin(tab_style=2), mode="add", target="contacts")
        inj._base = 4
        mapping = inj._stock_pages(act, fresh=True)
        self.assertEqual(mapping[act.INDEX_NEWS], 0)
        self.assertEqual(mapping[act.INDEX_CHATS], 1)
        self.assertEqual(mapping[act.INDEX_SETTINGS], 2)
        self.assertEqual(mapping[act.INDEX_PROFILE], 3)

        # And if indexToPosition() is unavailable while len(vis) == base, tabsView child order resolves [News=0, Chats=1]
        act.tabs[act.INDEX_CONTACTS].setVisibility(8)
        act.tabs[act.INDEX_CONTACTS].setAlpha(0.0)
        orig_idx_fn = act.indexToPosition
        act.indexToPosition = lambda _i: (_ for _ in ()).throw(RuntimeError("missing"))
        try:
            mapping_fb = inj._stock_pages(act, fresh=True)
            self.assertEqual(mapping_fb[act.INDEX_NEWS], 0)
            self.assertEqual(mapping_fb[act.INDEX_CHATS], 1)
            self.assertIsNone(mapping_fb[act.INDEX_CONTACTS])
            self.assertEqual(mapping_fb[act.INDEX_SETTINGS], 2)
            self.assertEqual(mapping_fb[act.INDEX_PROFILE], 3)
        finally:
            act.indexToPosition = orig_idx_fn

    def test_preview_helpers_and_tab_sheet_bar_work_with_shrunk_resources(self):
        act = FakeMainTabsActivity(news_tab_shown=True, shrink_strings=True)
        _ACTIVE_ACT[0] = act

        pv = tabs.make_preview_tab(act.getContext(), act.resourceProvider, "CHATS", "Chats")
        self.assertIsNotNone(pv)
        self.assertNotIn("LOC_ERR", str(pv.title_res))
        self.assertNotEqual(pv.title_res, 0)

        av = tabs.make_preview_avatar(act.getContext(), act.resourceProvider, "Profile")
        self.assertIsNotNone(av)
        self.assertNotEqual(av.title_res, 0)

        # In tab_sheet, "feed" maps to TabAnimation.NEWS, and when feed is on,
        # the bar matches TABS_ORDER: ["feed", "chats", "settings", "profile"].
        self.assertEqual(tab_sheet._ANIM["feed"], "NEWS")
        bar, slot = tab_sheet.stock_bar()
        self.assertEqual(slot, "feed")
        self.assertEqual(bar, ["feed", "chats", "settings", "profile"])

        preview_bar, _notes = tab_sheet.bar_for(_FakePlugin(tab_style=1), 1)
        self.assertEqual(preview_bar, ["music", "chats", "settings", "profile"])

        # Add mode bar_for matches ["feed", "chats", "settings", "profile"] order
        add_bar_at_2, _ = tab_sheet.bar_for(_FakePlugin(tab_style=2, tab_index="2"), 2)
        self.assertEqual(add_bar_at_2, ["feed", "music", "chats", "settings", "profile"])
        add_bar_end, _ = tab_sheet.bar_for(_FakePlugin(tab_style=2, tab_index=""), 2)
        self.assertEqual(add_bar_end, ["feed", "chats", "settings", "profile", "music"])

        # News animation name in tab_sheet._ANIM builds a valid GlassTabView preview
        news_pv = tabs.make_preview_tab(act.getContext(), act.resourceProvider, tab_sheet._ANIM["feed"], "News")
        self.assertIsNotNone(news_pv)
        self.assertEqual(news_pv.tab_animation.name(), "NEWS")


if __name__ == "__main__":
    unittest.main()
