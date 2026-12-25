from ..compat import find_class, jclass, jint, run_on_ui_thread
from elyx import strings
from ..safe import tolerated
from .. import tgnet

_MAX_CHATS = 20
_CAP = 10


class _QueueEditorLibraryTg:
    def _lib_capped(self, key, items):
        items = list(items)
        exp = self.__dict__.setdefault("_lib_search_exp", set())
        if len(items) <= _CAP:
            return items, None
        on = key in exp

        def toggle():
            exp.symmetric_difference_update({key})
            self._lib_render()
        label = strings("show_less") if on else strings("show_all")
        return (items if on else items[:_CAP]), [(label, toggle, label)]

    def _lib_chats_pick(self):
        """Telegram's own chat list, in plain select mode: it lists every chat (the Forward mode hides channels
        you cannot post in). Each tap adds that chat; the Done button closes the screen."""
        p, acc = self.p, self._tg_acc()
        data = p._lib_data()
        have = {int(c.get("d", 0)) for c in data.get("chats", []) if not c.get("tmp")}
        have |= {int(f.get("d", f.get("id", 0)) or 0) for f in data.get("friends", []) if not f.get("tmp")}

        def tapped(dids):
            ids = []
            with tolerated():
                for i in range(int(dids.size())):
                    it = dids.get(i)
                    ids.append(int(getattr(it, "dialogId", it)))
            MC = find_class("org.telegram.messenger.MessagesController").getInstance(acc)
            for did in dict.fromkeys(ids):
                if abs(did) >= (1 << 60):
                    continue
                if did in have:
                    p._bulletin(strings("already_in_library"), error=True)
                    continue
                with tolerated():
                    if did > 0:
                        user = None
                        with tolerated():
                            user = MC.getUser(jclass("java.lang.Long").valueOf(did))
                        p._friend_add_profile({"user": user, "userId": did, "account": acc})
                    else:
                        p._lib_add_chat(did, 0, self._tg_name(acc, did), acc)
                    have.add(did)
                    p._bulletin(strings("chats_pick_added", 1))
            with tolerated():
                self._lib_render()

        def add_done(picker, root):
            from ..android import _proxy
            ctx = root.getContext()
            dm = ctx.getResources().getDisplayMetrics()
            dp = lambda v: int(v * float(dm.density) + 0.5)
            fab = jclass("android.widget.ImageView")(ctx)
            bg = jclass("android.graphics.drawable.GradientDrawable")()
            bg.setShape(1)
            bg.setColor(self._theme("key_chats_actionBackground", self._theme("key_featuredStickers_addButton", -14575885)))
            fab.setBackground(bg)
            cid = int(ctx.getResources().getIdentifier("floating_check", "drawable", ctx.getPackageName()))
            if cid:
                fab.setImageResource(cid)
            fab.setScaleType(jclass("android.widget.ImageView$ScaleType").CENTER)
            fab.setContentDescription(strings("done"))
            with tolerated():
                fab.setElevation(float(dp(6)))
            fab.setTag("musicplus_done")
            fab.setOnClickListener(_proxy("android.view.View$OnClickListener", "onClick", lambda *a: ())(
                lambda: picker.finishFragment()))
            lp = jclass("android.widget.FrameLayout$LayoutParams")(dp(56), dp(56), 8388693)
            lp.setMargins(0, 0, dp(16), dp(16))
            root.addView(fab, lp)

        def restyle(picker, tries=0):
            with tolerated():
                picker.getActionBar().setTitle(strings("chats_pick_title"))
            with tolerated():
                root = picker.getFragmentView()
                if root is not None and root.findViewWithTag("musicplus_done") is None:
                    add_done(picker, root)
            if tries < 5:
                run_on_ui_thread(lambda: restyle(picker, tries + 1), 400)

        def go():
            try:
                from ..compat import dynamic_proxy, get_last_fragment
                DA = find_class("org.telegram.ui.DialogsActivity")
                args = jclass("android.os.Bundle")()
                args.putBoolean("onlySelect", True)
                args.putBoolean("checkCanWrite", False)
                args.putBoolean("allowSwitchAccount", False)
                args.putInt("dialogsType", 0)
                picker = DA(args)

                class _Delegate(dynamic_proxy(jclass("org.telegram.ui.DialogsActivity$DialogsActivityDelegate"))):
                    def didSelectDialogs(self, *a):
                        try:
                            tapped(a[1])
                        except Exception:
                            pass
                        return False
                picker.setDelegate(_Delegate())
                with tolerated():
                    picker.setResetDelegate(False)
                frag = get_last_fragment()
                if frag is None:
                    frag = find_class("org.telegram.ui.LaunchActivity").getLastFragment()
                frag.presentFragment(picker)
                restyle(picker)
            except Exception as e:
                p._bulletin("%s (%s: %s)" % (strings("add_a_chat_from_its_music"), type(e).__name__, str(e)[:90]),
                            error=True)
        run_on_ui_thread(go)

    def _tg_acc(self):
        return int(find_class("org.telegram.messenger.UserConfig").selectedAccount)

    def _tg_name(self, acc, did):
        DO = find_class("org.telegram.messenger.DialogObject")
        with tolerated():
            return str(DO.getName(jint(acc), int(did)) or "")
        with tolerated():
            return str(DO.getName(int(did)) or "")
        return ""

    def _tg_chats(self, acc, q, done):
        skip = {int(c.get("d", 0)) for c in self.p._lib_data().get("chats", [])}
        skip |= {int(f.get("d", f.get("id", 0)) or 0) for f in self.p._lib_data().get("friends", [])}
        found = {}
        with tolerated():
            mc = find_class("org.telegram.messenger.MessagesController").getInstance(acc)
            al = mc.getAllDialogs()
            for i in range(int(al.size())):
                did = int(al.get(i).id)
                if did in skip or did in found:
                    continue
                name = self._tg_name(acc, did)
                if name and q in name.casefold():
                    found[did] = name
                    if len(found) >= _MAX_CHATS:
                        break
        if len(found) >= _MAX_CHATS:
            done(found)
            return
        try:
            from ..sheets import _jc
            req = _jc("org.telegram.tgnet.TLRPC$TL_contacts_search")()
            req.q = q
            req.limit = _MAX_CHATS
            MO = _jc("org.telegram.messenger.MessageObject")

            def on_res(res, err):
                with tolerated():
                    if res is not None:
                        with tolerated():
                            mc.putUsers(res.users, False)
                            mc.putChats(res.chats, False)
                        for lst in (res.my_results, res.results):
                            for i in range(int(lst.size())):
                                did = int(MO.getPeerId(lst.get(i)))
                                if did and did not in skip and did not in found:
                                    name = self._tg_name(acc, did)
                                    if name:
                                        found[did] = name
                run_on_ui_thread(lambda: done(found))
            tgnet.send(acc, req, on_res)
        except Exception:
            done(found)

    def _tg_music(self, acc, q, done):
        try:
            from ..sheets import _jc
            req = _jc("org.telegram.tgnet.TLRPC$TL_messages_searchGlobal")()
            req.q = q
            req.filter = _jc("org.telegram.tgnet.TLRPC$TL_inputMessagesFilterMusic")()
            req.offset_peer = _jc("org.telegram.tgnet.TLRPC$TL_inputPeerEmpty")()
            req.limit = 40
            MO = _jc("org.telegram.messenger.MessageObject")
            mc = _jc("org.telegram.messenger.MessagesController").getInstance(acc)

            def on_res(res, err):
                out = []
                with tolerated():
                    if res is not None:
                        with tolerated():
                            mc.putUsers(res.users, False)
                            mc.putChats(res.chats, False)
                        msgs = res.messages
                        for i in range(int(msgs.size())):
                            tl = msgs.get(i)
                            with tolerated():
                                tl.dialog_id = int(MO.getDialogId(tl))
                            with tolerated():
                                mo = MO(acc, tl, False, True)
                                if mo.isMusic():
                                    out.append(mo)
                run_on_ui_thread(lambda: done(out))
            tgnet.send(acc, req, on_res)
        except Exception:
            done([])

    def _lib_tg_live(self, tok, query):
        return (tok is self.__dict__.get("_tg_tok") and self._lib_tab()
                and self.lib_state == ("home", None)
                and str(self.lib_search_query or "").strip().casefold() == query)

    def _lib_tg_search(self, query, seen):
        tok = self._tg_tok = object()
        acc = self._tg_acc()
        cache = self.__dict__.get("_tg_cache")
        if cache is not None and cache[0] == query:
            if cache[1] is not None:
                self._lib_tg_show_chats(acc, cache[1])
            if cache[2] is not None:
                self._lib_tg_show_music(cache[2], seen)
            if cache[1] is not None and cache[2] is not None:
                return
        else:
            cache = self._tg_cache = [query, None, None]

        def chats_done(found):
            cache[1] = found
            if self._lib_tg_live(tok, query):
                self._lib_tg_show_chats(acc, found)

        def music_done(msgs):
            cache[2] = msgs
            if self._lib_tg_live(tok, query):
                self._lib_tg_show_music(msgs, seen)
        if cache[1] is None:
            self._tg_chats(acc, query, chats_done)
        if cache[2] is None:
            self._tg_music(acc, query, music_done)

    def _lib_tg_show_chats(self, acc, found):
        total = len(found)
        items, extra = self._lib_capped("tg_chats", found.items())
        if not items:
            return
        self._lib_label(strings("telegram_chats"), str(total), extra=extra)
        for i, (did, name) in enumerate(items):
            def open_chat(d=did, n=name):
                self._lib_tg_chat_dialog(d, n, acc)
            self._lib_row(name, strings("tap_to_add_chat_to_library"), open_chat, i == 0, i == len(items) - 1,
                          glyph=("msg_groups", "msg_discussion", "msg_channel"), avatar_did=did, avatar_acc=acc)

    def _lib_tg_show_music(self, msgs, seen):
        fresh = []
        for m in msgs:
            with tolerated():
                key = self._lib_key(m)
                if key is not None and key in seen:
                    continue
                fresh.append(m)
        total = len(fresh)
        fresh, extra = self._lib_capped("tg_music", fresh)
        if not fresh:
            return
        self._lib_label(strings("telegram_music"), str(total), extra=extra)
        for i, m in enumerate(fresh):
            self._lib_track_row(
                m, None, lambda mm=m: self.p._lib_play_msgs([mm], "play"),
                lambda mm=m: self._lib_track_menu(mm, None, None, selectable=False),
                i == 0, i == len(fresh) - 1, selectable=False)

    def _lib_tg_counts(self, did, acc, got_chat, got_prof):
        from ..sheets import _jc
        from ..helpers import _tl_resolve
        def count(res):
            n = int(getattr(res, "count", 0) or 0)
            if not n:
                with tolerated():
                    n = int(res.messages.size())
            return n
        def reply(cb, res, err):
            v = -1
            if res is not None and err is None:
                with tolerated():
                    v = count(res)
            run_on_ui_thread(lambda: cb(v))
        try:
            mcn = _jc("org.telegram.messenger.MessagesController").getInstance(acc)
        except Exception:
            got_chat(-1)
            got_prof(-1)
            return
        try:
            req = _jc("org.telegram.tgnet.TLRPC$TL_messages_search")()
            req.q = ""
            req.filter = _jc("org.telegram.tgnet.TLRPC$TL_inputMessagesFilterMusic")()
            req.limit = 1
            from ..telegram_io import _input_peer
            req.peer = _input_peer(self.p, acc, int(did))
            tgnet.send(acc, req, lambda r, e: reply(got_chat, r, e))
        except Exception:
            got_chat(-1)
        if int(did) > 0:
            try:
                cls = _tl_resolve("TL_users_getSavedMusic", "TL_getSavedMusic", "TL_account_getSavedMusic", "getSavedMusic")
                req = cls()
                req.id = self.p._pm_input_user(did, 0, acc)
                req.offset = 0
                req.limit = 1
                req.hash = 0
                tgnet.send(acc, req, lambda r, e: reply(got_prof, r, e))
            except Exception:
                got_prof(-1)

    def _lib_tg_chat_dialog(self, did, name, acc):
        from ..sheets import _jc
        from ..android import _proxy
        p = self.p
        did = int(did)
        profile = did > 0 and p._lib_saved_account(did, acc) is None and not p._lib_is_bot(did, acc)
        st = {"chat": None, "prof": None}
        holder = {}
        def fmt(v):
            if v is None:
                return strings("counting")
            return "\u2014" if v < 0 else strings("n_tracks", v)
        def text():
            if profile:
                return (strings("tab_profile_music") + ": " + fmt(st["prof"]) + "\n"
                        + strings("tab_shared_music") + ": " + fmt(st["chat"]))
            return fmt(st["chat"])
        def refresh():
            with tolerated():
                d = holder.get("dlg")
                if d is not None:
                    d.setMessage(text())
        def set_chat(v):
            st["chat"] = v
            refresh()
        def set_prof(v):
            st["prof"] = v
            refresh()
        def entry():
            return next((c for c in p._lib_data()["chats"] if int(c["d"]) == did and int(c["t"]) == 0), None)
        def view_friend():
            if self._lib_friend(did) is None:
                h = 0
                with tolerated():
                    u = _jc("org.telegram.messenger.MessagesController").getInstance(acc).getUser(
                        jclass("java.lang.Long").valueOf(did))
                    h = int(getattr(u, "access_hash", 0) or 0)
                p._lib_data()["friends"].append({"d": did, "h": h, "a": int(acc), "n": name, "tmp": True})
            self._lib_go("friend", did)
        def view():
            new = p._lib_add_chat(did, 0, name, acc)
            if new:
                with tolerated():
                    entry()["tmp"] = True
            self._lib_go("chat", (did, 0))
        def add():
            p._lib_add_chat(did, 0, name, acc)
            with tolerated():
                entry().pop("tmp", None)
                p._lib_save()
            p._bulletin(strings("added_n_to_library_chats", name))
            self._lib_render()
        def friend():
            user = None
            with tolerated():
                user = _jc("org.telegram.messenger.MessagesController").getInstance(acc).getUser(did)
            p._friend_add_profile({"user": user, "userId": did, "account": acc})
        act = self.act
        click = _proxy("org.telegram.ui.ActionBar.AlertDialog$OnButtonClickListener", "onClick")
        b = _jc("org.telegram.ui.ActionBar.AlertDialog$Builder")(act)
        b.setTitle(name)
        b.setMessage(text())
        if profile:
            b.setPositiveButton(strings("view"), click(lambda d, w: view_friend()))
            b.setNegativeButton(strings("add_as_friend"), click(lambda d, w: friend()))
        else:
            b.setPositiveButton(strings("view"), click(lambda d, w: view()))
            b.setNeutralButton(strings("add_chat_to_library"), click(lambda d, w: add()))
            b.setNegativeButton(strings("cancel"), click(lambda d, w: None))
        dlg = b.create()
        holder["dlg"] = dlg
        dlg.show()
        self._lib_tg_counts(did, acc, set_chat, set_prof)
