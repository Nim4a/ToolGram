package org.toolgram.musicplus;

import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;

import com.chaquo.python.PyException;
import com.chaquo.python.PyObject;

import org.telegram.messenger.FileLog;
import org.telegram.messenger.MessageObject;
import org.telegram.ui.Cells.ChatMessageCell;

import de.robv.android.xposed.XC_MethodHook;
import de.robv.android.xposed.XposedBridge;

import java.lang.reflect.Field;
import java.lang.reflect.Member;
import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.List;
import java.util.WeakHashMap;

/**
 * Bridges Python MethodHook instances (with before_hooked_method / after_hooked_method)
 * to exteraHook's XposedBridge (de.robv.android.xposed.XC_MethodHook), and provides pure-Java
 * hot-path guards & handlers so per-frame / per-touch / non-music cells never acquire the Python GIL.
 */
public final class PyHookBridge {

    private PyHookBridge() {}

    // ---- Pure-Java MiniRow fast-path state (UI thread) ----
    private static final class MiniRowState {
        View root;
        int heightPx;
        boolean taken;
        int savedStyle = Integer.MIN_VALUE;
    }

    private static final WeakHashMap<View, MiniRowState> MINI_ROWS = new WeakHashMap<>();
    private static volatile boolean anyMiniRowTaken = false;
    private static volatile Field fcvCurrentStyleField;
    private static volatile boolean fcvCurrentStyleSearched = false;
    private static volatile Method viewSetMeasuredDimMethod;

    // ---- Pure-Java ChatCard fast-path state ----
    private static volatile boolean chatCardEnabled = true;
    private static volatile View activeCardTouchCell = null;

    public static void setChatCardEnabled(boolean enabled) {
        chatCardEnabled = enabled;
        if (!enabled) {
            activeCardTouchCell = null;
        }
    }

    public static void setMiniRowState(View fcv, View root, int heightPx, boolean taken) {
        if (fcv == null) return;
        synchronized (MINI_ROWS) {
            MiniRowState st = MINI_ROWS.get(fcv);
            if (st == null) {
                st = new MiniRowState();
                MINI_ROWS.put(fcv, st);
            }
            st.root = root;
            st.heightPx = heightPx;
            st.taken = taken;
            if (!taken) {
                st.savedStyle = Integer.MIN_VALUE;
            }
            boolean any = false;
            for (MiniRowState v : MINI_ROWS.values()) {
                if (v != null && v.taken) {
                    any = true;
                    break;
                }
            }
            anyMiniRowTaken = any;
        }
    }

    public static void clearMiniRowState(View fcv) {
        if (fcv == null) return;
        synchronized (MINI_ROWS) {
            MINI_ROWS.remove(fcv);
            boolean any = false;
            for (MiniRowState v : MINI_ROWS.values()) {
                if (v != null && v.taken) {
                    any = true;
                    break;
                }
            }
            anyMiniRowTaken = any;
        }
    }

    private static Field resolveCurrentStyleField(Class<?> fcvCls) {
        if (fcvCurrentStyleSearched) return fcvCurrentStyleField;
        fcvCurrentStyleSearched = true;
        Class<?> c = fcvCls;
        while (c != null) {
            try {
                Field f = c.getDeclaredField("currentStyle");
                f.setAccessible(TrueHack());
                fcvCurrentStyleField = f;
                return f;
            } catch (Throwable ignored) {
                c = c.getSuperclass();
            }
        }
        return null;
    }

    private static boolean TrueHack() {
        return true;
    }

    private static Method resolveSetMeasuredDimension() {
        Method m = viewSetMeasuredDimMethod;
        if (m != null) return m;
        try {
            m = View.class.getDeclaredMethod("setMeasuredDimension", int.class, int.class);
            m.setAccessible(true);
            viewSetMeasuredDimMethod = m;
        } catch (Throwable t) {
            FileLog.e("[MusicPlus] resolveSetMeasuredDimension failed: " + t.getMessage(), t);
        }
        return m;
    }

    public static List<XC_MethodHook.Unhook> installFastMiniRowHooks(Class<?> fcvClass) {
        List<XC_MethodHook.Unhook> result = new ArrayList<>();
        if (fcvClass == null) return result;
        resolveCurrentStyleField(fcvClass);
        resolveSetMeasuredDimension();

        XC_MethodHook heightHook = new XC_MethodHook() {
            @Override
            public void afterHookedMethod(MethodHookParam param) {
                if (!anyMiniRowTaken) return;
                Object res = param.getResult();
                if (!(res instanceof Integer) || ((Integer) res) <= 0) return;
                MiniRowState st;
                synchronized (MINI_ROWS) {
                    st = MINI_ROWS.get(param.thisObject);
                }
                if (st != null && st.taken && st.heightPx > 0) {
                    param.setResult(st.heightPx);
                }
            }
        };

        XC_MethodHook measureHook = new XC_MethodHook() {
            @Override
            public void afterHookedMethod(MethodHookParam param) {
                if (!anyMiniRowTaken) return;
                if (!(param.thisObject instanceof View)) return;
                View fcv = (View) param.thisObject;
                MiniRowState st;
                synchronized (MINI_ROWS) {
                    st = MINI_ROWS.get(fcv);
                }
                if (st != null && st.taken && st.heightPx > 0 && fcv.getMeasuredHeight() != st.heightPx) {
                    Method smd = resolveSetMeasuredDimension();
                    if (smd != null) {
                        try {
                            smd.invoke(fcv, fcv.getMeasuredWidth(), st.heightPx);
                        } catch (Throwable ignored) {}
                    }
                }
            }
        };

        XC_MethodHook drawHook = new XC_MethodHook() {
            @Override
            public void beforeHookedMethod(MethodHookParam param) {
                if (!anyMiniRowTaken) return;
                if (!(param.thisObject instanceof ViewGroup)) return;
                ViewGroup fcv = (ViewGroup) param.thisObject;
                MiniRowState st;
                synchronized (MINI_ROWS) {
                    st = MINI_ROWS.get(fcv);
                }
                if (st == null || !st.taken) return;
                int count = fcv.getChildCount();
                for (int i = 0; i < count; i++) {
                    View c = fcv.getChildAt(i);
                    if (c != st.root && c.getVisibility() != View.GONE) {
                        c.setVisibility(View.GONE);
                    }
                }
                if (st.heightPx > 0) {
                    ViewGroup.LayoutParams lp = fcv.getLayoutParams();
                    if (lp != null && lp.height > 0 && lp.height != st.heightPx) {
                        lp.height = st.heightPx;
                        fcv.setLayoutParams(lp);
                    }
                    if (st.root != null) {
                        ViewGroup.LayoutParams rlp = st.root.getLayoutParams();
                        if (rlp != null && rlp.height != st.heightPx) {
                            rlp.height = st.heightPx;
                            st.root.setLayoutParams(rlp);
                        }
                    }
                }
                Field f = resolveCurrentStyleField(fcv.getClass());
                if (f != null) {
                    try {
                        int cur = f.getInt(fcv);
                        if (cur == 0) {
                            st.savedStyle = 0;
                            f.setInt(fcv, -1);
                        } else {
                            st.savedStyle = Integer.MIN_VALUE;
                        }
                    } catch (Throwable ignored) {}
                }
            }

            @Override
            public void afterHookedMethod(MethodHookParam param) {
                if (!anyMiniRowTaken) return;
                if (!(param.thisObject instanceof View)) return;
                MiniRowState st;
                synchronized (MINI_ROWS) {
                    st = MINI_ROWS.get(param.thisObject);
                }
                if (st != null && st.savedStyle != Integer.MIN_VALUE) {
                    int old = st.savedStyle;
                    st.savedStyle = Integer.MIN_VALUE;
                    Field f = fcvCurrentStyleField;
                    if (f != null) {
                        try {
                            f.setInt(param.thisObject, old);
                        } catch (Throwable ignored) {}
                    }
                }
            }
        };

        try {
            for (Method m : fcvClass.getDeclaredMethods()) {
                String n = m.getName();
                if ("dispatchDraw".equals(n)) {
                    XC_MethodHook.Unhook u = XposedBridge.hookMethod(m, drawHook);
                    if (u != null) result.add(u);
                } else if ("onMeasure".equals(n)) {
                    XC_MethodHook.Unhook u = XposedBridge.hookMethod(m, measureHook);
                    if (u != null) result.add(u);
                } else if (n.contains("eight") && m.getParameterTypes().length == 0 && m.getReturnType() == int.class) {
                    XC_MethodHook.Unhook u = XposedBridge.hookMethod(m, heightHook);
                    if (u != null) result.add(u);
                }
            }
        } catch (Throwable t) {
            FileLog.e("[MusicPlus] installFastMiniRowHooks failed: " + t.getMessage(), t);
        }
        return result;
    }

    public static List<XC_MethodHook.Unhook> hookChatCardTouch(Class<?> cellClass, PyObject handler) {
        List<XC_MethodHook.Unhook> result = new ArrayList<>();
        if (cellClass == null || handler == null) return result;
        final PyObject beforeFn = extractFn(handler, "before_hooked_method");
        if (beforeFn == null) return result;
        try {
            for (Method m : cellClass.getDeclaredMethods()) {
                if (!"onTouchEvent".equals(m.getName())) continue;
                XC_MethodHook cb = new XC_MethodHook() {
                    private volatile boolean active = true;

                    @Override
                    public void beforeHookedMethod(MethodHookParam param) {
                        if (!active || !chatCardEnabled) return;
                        Object thisObj = param.thisObject;
                        if (!(thisObj instanceof ChatMessageCell)) return;
                        ChatMessageCell cell = (ChatMessageCell) thisObj;
                        MessageObject msg = cell.getMessageObject();
                        boolean isMusic = msg != null && msg.isMusic();
                        if (!isMusic && activeCardTouchCell != cell) {
                            return;
                        }
                        int action = -1;
                        if (param.args != null && param.args.length > 0 && param.args[0] instanceof MotionEvent) {
                            action = ((MotionEvent) param.args[0]).getActionMasked();
                        }
                        try {
                            beforeFn.call(param);
                            if (action == MotionEvent.ACTION_DOWN && Boolean.TRUE.equals(param.getResult())) {
                                activeCardTouchCell = cell;
                            } else if (activeCardTouchCell == cell && (action == MotionEvent.ACTION_UP || action == MotionEvent.ACTION_CANCEL)) {
                                activeCardTouchCell = null;
                            }
                        } catch (PyException e) {
                            FileLog.e("[MusicPlus card touch] " + e.getMessage(), e);
                        } catch (Throwable t) {
                            FileLog.e("[MusicPlus card touch] " + t.getMessage(), t);
                        }
                    }
                };
                XC_MethodHook.Unhook u = XposedBridge.hookMethod(m, cb);
                if (u != null) result.add(u);
            }
        } catch (Throwable t) {
            FileLog.e("[MusicPlus] hookChatCardTouch failed: " + t.getMessage(), t);
        }
        return result;
    }

    public static List<XC_MethodHook.Unhook> hookChatCardDocLayout(Class<?> cellClass, PyObject handler) {
        List<XC_MethodHook.Unhook> result = new ArrayList<>();
        if (cellClass == null || handler == null) return result;
        final PyObject afterFn = extractFn(handler, "after_hooked_method");
        if (afterFn == null) return result;
        try {
            for (Method m : cellClass.getDeclaredMethods()) {
                if (!"createDocumentLayout".equals(m.getName())) continue;
                XC_MethodHook cb = new XC_MethodHook() {
                    @Override
                    public void afterHookedMethod(MethodHookParam param) {
                        if (!chatCardEnabled) return;
                        Object[] args = param.args;
                        if (args == null || args.length < 2) return;
                        if (!(args[0] instanceof Integer) || ((Integer) args[0]) <= 0) return;
                        if (!(args[1] instanceof MessageObject) || !((MessageObject) args[1]).isMusic()) return;
                        try {
                            afterFn.call(param);
                        } catch (PyException e) {
                            FileLog.e("[MusicPlus card docLayout] " + e.getMessage(), e);
                        } catch (Throwable t) {
                            FileLog.e("[MusicPlus card docLayout] " + t.getMessage(), t);
                        }
                    }
                };
                XC_MethodHook.Unhook u = XposedBridge.hookMethod(m, cb);
                if (u != null) result.add(u);
            }
        } catch (Throwable t) {
            FileLog.e("[MusicPlus] hookChatCardDocLayout failed: " + t.getMessage(), t);
        }
        return result;
    }

    public static List<XC_MethodHook.Unhook> hookChatCardDraw(Class<?> targetClass, String methodName, PyObject handler) {
        List<XC_MethodHook.Unhook> result = new ArrayList<>();
        if (targetClass == null || methodName == null || handler == null) return result;
        final PyObject afterFn = extractFn(handler, "after_hooked_method");
        if (afterFn == null) return result;
        final boolean legacyContent = "drawContent".equals(methodName);
        try {
            for (Method m : targetClass.getDeclaredMethods()) {
                if (!methodName.equals(m.getName())) continue;
                XC_MethodHook cb = new XC_MethodHook() {
                    @Override
                    public void afterHookedMethod(MethodHookParam param) {
                        if (!chatCardEnabled) return;
                        if (legacyContent && param.thisObject instanceof ChatMessageCell) {
                            MessageObject msg = ((ChatMessageCell) param.thisObject).getMessageObject();
                            if (msg == null || !msg.isMusic()) return;
                        }
                        try {
                            afterFn.call(param);
                        } catch (PyException e) {
                            FileLog.e("[MusicPlus card draw] " + e.getMessage(), e);
                        } catch (Throwable t) {
                            FileLog.e("[MusicPlus card draw] " + t.getMessage(), t);
                        }
                    }
                };
                XC_MethodHook.Unhook u = XposedBridge.hookMethod(m, cb);
                if (u != null) result.add(u);
            }
        } catch (Throwable t) {
            FileLog.e("[MusicPlus] hookChatCardDraw failed: " + t.getMessage(), t);
        }
        return result;
    }

    private static PyObject extractFn(PyObject handler, String key) {
        if (handler == null) return null;
        try {
            if (handler.containsKey(key)) {
                return handler.get(key);
            }
        } catch (Throwable ignored) {}
        return null;
    }

    public static final class Callback extends XC_MethodHook {
        private final PyObject beforeFn;
        private final PyObject afterFn;
        private volatile boolean active = true;

        Callback(PyObject handler) {
            this.beforeFn = extractFn(handler, "before_hooked_method");
            this.afterFn = extractFn(handler, "after_hooked_method");
        }

        public void disable() {
            active = false;
        }

        @Override
        public void beforeHookedMethod(MethodHookParam param) {
            if (!active || beforeFn == null) return;
            try {
                beforeFn.call(param);
            } catch (PyException e) {
                FileLog.e("[MusicPlus hook before] " + e.getMessage(), e);
            } catch (Throwable t) {
                FileLog.e("[MusicPlus hook before] " + t.getMessage(), t);
            }
        }

        @Override
        public void afterHookedMethod(MethodHookParam param) {
            if (!active || afterFn == null) return;
            try {
                afterFn.call(param);
            } catch (PyException e) {
                FileLog.e("[MusicPlus hook after] " + e.getMessage(), e);
            } catch (Throwable t) {
                FileLog.e("[MusicPlus hook after] " + t.getMessage(), t);
            }
        }
    }

    public static XC_MethodHook.Unhook hookMethod(Member member, PyObject handler) {
        if (member == null || handler == null) return null;
        try {
            Callback cb = new Callback(handler);
            return XposedBridge.hookMethod(member, cb);
        } catch (Throwable t) {
            FileLog.e("[MusicPlus] hookMethod failed for " + member + ": " + t.getMessage(), t);
            return null;
        }
    }

    public static List<XC_MethodHook.Unhook> hookAllMethods(Class<?> clazz, String methodName, PyObject handler) {
        List<XC_MethodHook.Unhook> result = new ArrayList<>();
        if (clazz == null || methodName == null || handler == null) return result;
        try {
            Method[] methods = clazz.getDeclaredMethods();
            for (Method m : methods) {
                if (methodName.equals(m.getName())) {
                    try {
                        Callback cb = new Callback(handler);
                        XC_MethodHook.Unhook u = XposedBridge.hookMethod(m, cb);
                        if (u != null) {
                            result.add(u);
                        }
                    } catch (Throwable t) {
                        FileLog.e("[MusicPlus] hookAllMethods failed for " + clazz.getName() + "." + methodName + ": " + t.getMessage(), t);
                    }
                }
            }
        } catch (Throwable t) {
            FileLog.e("[MusicPlus] hookAllMethods scan failed for " + clazz.getName() + "." + methodName + ": " + t.getMessage(), t);
        }
        return result;
    }

    public static void unhook(Object handle) {
        if (handle instanceof XC_MethodHook.Unhook) {
            try {
                XC_MethodHook.Unhook u = (XC_MethodHook.Unhook) handle;
                XC_MethodHook cb = u.getCallback();
                if (cb instanceof Callback) {
                    ((Callback) cb).disable();
                }
                u.unhook();
            } catch (Throwable t) {
                FileLog.e("[MusicPlus] unhook failed: " + t.getMessage(), t);
            }
        }
    }
}
