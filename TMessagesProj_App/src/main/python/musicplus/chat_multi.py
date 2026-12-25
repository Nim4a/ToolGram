from elyx import strings

from .compat import MethodHook, find_class, get_last_fragment, jclass, jint, run_on_ui_thread
from .android import _proxy
from .chat_card import _fld
from . import reflect
from .safe import tolerated

_CHAT = "org.telegram.ui.ChatActivity"
_ID = 9971


def _jl(a):
    return [a.get(i) for i in range(int(a.size()))] if a is not None else []


class _ChatMulti:
    pass

    def __init__(self, plugin):
        self.p = plugin
        self.grp = None
        self.chat = None
        self.items = {}

    def install(self):
        chat = find_class(_CHAT)
        if chat is None:
            return False
        me = self

        class Menu(MethodHook):
            def after_hooked_method(self, param):
                with tolerated():
                    me.grab(param.thisObject)
                    me.skin_popup(param.thisObject)

        class Sel(MethodHook):
            def after_hooked_method(self, param):
                with tolerated():
                    me.sync(param.thisObject)

        class Res(MethodHook):
            def after_hooked_method(self, param):
                me.chat = param.thisObject

        class Bar(MethodHook):
            def after_hooked_method(self, param):
                with tolerated():
                    me.skin_popup(param.thisObject, "popupWindow")

        with tolerated():
            u = self.p.hook_all_methods(find_class("org.telegram.ui.ActionBar.ActionBarMenuItem"), "toggleSubMenu", Bar())
            if u:
                self.p._hooks.extend(u if isinstance(u, list) else [u])

        ok = False
        for name, h in (("createMenu", Menu), ("addToSelectedMessages", Sel), ("onResume", Res)):
            with tolerated():
                u = self.p.hook_all_methods(chat, name, h())
                if u:
                    self.p._hooks.extend(u if isinstance(u, list) else [u])
                    ok = True
        return ok

    def stop(self):
        self.grp = None
        self.items.clear()

    @staticmethod
    def _music(msgs):
        out = []
        for m in msgs or []:
            with tolerated():
                if m is not None and bool(m.isMusic()):
                    out.append(m)
        return out

    def grab(self, chat):
        self.chat = chat
        g = _fld(chat, "selectedObjectGroup")
        self.grp = None
        if g is None:
            return
        msgs = self._music(_jl(g.messages))
        if len(msgs) > 1:
            self.grp = {int(m.getId()) for m in msgs}, msgs

    def group_for(self, msg):
        if msg is None:
            return None
        g = self.grp
        with tolerated():
            if g is not None and int(msg.getId()) in g[0]:
                return g[1]
        with tolerated():
            frags = [self.chat, get_last_fragment()]
        for f in frags:
            with tolerated():
                grp = f.getValidGroupedMessage(msg)
                msgs = self._music(_jl(grp.messages))
                if len(msgs) > 1:
                    return msgs
        return None

    def selected(self, chat):
        arr = _fld(chat, "selectedMessagesIds")
        out = []
        if arr is None:
            return out
        for a in range(2):
            sa = arr[a]
            for b in range(int(sa.size())):
                out.append(sa.valueAt(b))
        out.sort(key=lambda m: int(m.getId()))
        return out

    def _icon(self, ctx):
        res, pkg = ctx.getResources(), ctx.getPackageName()
        for n in ("files_music", "msg_media", "msg_download"):
            i = int(res.getIdentifier(n, "drawable", pkg))
            if i:
                return i
        return 0

    def _mark(self, ctx):
        d = self.__dict__.get("_md")
        if d is None:
            from . import brand
            raw = brand.icon64_bytes()
            bmp = jclass("android.graphics.BitmapFactory").decodeByteArray(raw, 0, len(raw))
            sz = int(ctx.getResources().getDisplayMetrics().density * 22)
            bmp = jclass("android.graphics.Bitmap").createScaledBitmap(bmp, sz, sz, True)
            d = self._md = jclass("android.graphics.drawable.BitmapDrawable")(ctx.getResources(), bmp)
        return d

    def _item(self, chat):
        bar = _fld(chat, "actionBar")
        menu = bar.createActionMode()
        item = menu.getItem(jint(_ID))
        if item is None:
            ctx = chat.getContext()
            dp48 = int(48 * float(ctx.getResources().getDisplayMetrics().density))
            item = menu.addItemWithWidth(jint(_ID), jint(self._icon(ctx)), jint(dp48), "Music +")
            with tolerated():
                iv = item.getIconView()
                iv.setImageDrawable(self._mark(ctx))
                pd = int(5 * float(ctx.getResources().getDisplayMetrics().density))
                iv.setPadding(pd, pd, pd, pd)
            with tolerated():
                idx = -1
                for i in range(int(menu.getChildCount())):
                    v = menu.getChildAt(i)
                    if not item.equals(v) and str(v.getClass().getSimpleName()) == "ActionBarMenuItem":
                        idx = i
                        break
                if idx >= 0:
                    menu.removeView(item)
                    menu.addView(item, idx)
            L = _proxy("android.view.View$OnClickListener", "onClick")
            item.setOnClickListener(L(lambda *a, c=chat: self.open(c)))
        return item

    def skin_popup(self, owner, field="scrimPopupWindow"):
        Run = _proxy("java.lang.Runnable", "run")
        h = jclass("android.os.Handler")(jclass("android.os.Looper").getMainLooper())
        for ms in (0, 60, 200, 450):
            h.postDelayed(Run(lambda o=owner: self._skin(o, field)), jint(ms))

    def _skin(self, owner, field):
        with tolerated():
            w = _fld(owner, field)
            if w is None or not bool(w.isShowing()):
                return
            self._walk(w.getContentView(), self._mark(owner.getContext()))

    def _walk(self, v, d):
        with tolerated():
            if str(v.getClass().getSimpleName()) == "ActionBarMenuSubItem":
                t = v.getTextView()
                if t is not None and str(t.getText()) == "Music +":
                    v.imageView.setImageDrawable(d)
                return
        with tolerated():
            for i in range(int(v.getChildCount())):
                self._walk(v.getChildAt(i), d)

    def sync(self, chat):
        bar = _fld(chat, "actionBar")
        if bar is None or not bool(bar.isActionModeShowed()):
            return
        sel = self.selected(chat)
        item = self._item(chat)
        ok = bool(sel) and len(self._music(sel)) == len(sel)
        item.setVisibility(0 if ok else 8)

    def open(self, chat):
        msgs = self._music(self.selected(chat))
        if not msgs:
            return
        frag = get_last_fragment()
        act = frag.getParentActivity() if frag is not None else None
        if act is None:
            return
        self.p._multi_sheet(act, msgs, strings("n_selected", len(msgs)), clear=chat.clearSelectionMode)
