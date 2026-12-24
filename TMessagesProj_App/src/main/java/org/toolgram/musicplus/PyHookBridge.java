package org.toolgram.musicplus;

import com.chaquo.python.PyException;
import com.chaquo.python.PyObject;

import org.telegram.messenger.FileLog;

import de.robv.android.xposed.XC_MethodHook;
import de.robv.android.xposed.XposedBridge;

import java.lang.reflect.Member;
import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.List;

/**
 * Bridges Python MethodHook instances (with before_hooked_method / after_hooked_method)
 * to exteraHook's XposedBridge (de.robv.android.xposed.XC_MethodHook).
 */
public final class PyHookBridge {

    private PyHookBridge() {}

    public static final class Callback extends XC_MethodHook {
        private final PyObject beforeFn;
        private final PyObject afterFn;
        private volatile boolean active = true;

        Callback(PyObject handler) {
            PyObject b = null;
            PyObject a = null;
            if (handler != null) {
                try {
                    if (handler.containsKey("before_hooked_method")) {
                        b = handler.get("before_hooked_method");
                    }
                } catch (Throwable ignored) {}
                try {
                    if (handler.containsKey("after_hooked_method")) {
                        a = handler.get("after_hooked_method");
                    }
                } catch (Throwable ignored) {}
            }
            this.beforeFn = b;
            this.afterFn = a;
        }

        public void disable() {
            active = false;
        }

        @Override
        protected void beforeHookedMethod(MethodHookParam param) {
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
        protected void afterHookedMethod(MethodHookParam param) {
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
