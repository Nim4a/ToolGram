package org.toolgram.musicplus;

import android.content.Context;
import android.content.SharedPreferences;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;
import com.exteragram.messenger.plugins.ui.PluginSettingsActivity;

import de.robv.android.xposed.XposedBridge;

import org.telegram.messenger.AndroidUtilities;
import org.telegram.messenger.ApplicationLoader;
import org.telegram.messenger.FileLog;
import org.telegram.ui.ActionBar.BaseFragment;

import java.lang.ref.WeakReference;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Hosts the embedded Music+ Python plugin inside ToolGram using Chaquopy + exteraHook.
 *
 * Startup order:
 *  1. ApplicationLoaderImpl.onCreate() calls MusicPlusHost.earlyInit() to disable ART profile saver.
 *  2. MusicPlusHost.startAsync(context) boots Python on a dedicated low-priority daemon thread
 *     (leaving Telegram's Utilities.globalQueue completely unblocked during cold start), imports
 *     `musicplus_bootstrap`, instantiates SmartMusicQueue and calls on_plugin_load().
 *  3. Registers itself as MusicPlusBridge.Delegate so ChatActivity, ProfileActivity, SettingsActivity
 *     can invoke Music+ menus, player sheet, and native settings directly.
 */
public final class MusicPlusHost {

    private static final String PREFS_NAME = "toolgram_musicplus_settings";

    private static final AtomicBoolean started = new AtomicBoolean(false);
    private static volatile boolean ready = false;
    private static volatile PyObject bootstrapModule;
    private static volatile WeakReference<PluginSettingsActivity> activeSettingsRef;

    private MusicPlusHost() {}

    public static void earlyInit() {
        try {
            XposedBridge.disableProfileSaver();
        } catch (Throwable t) {
            FileLog.e("[MusicPlus] earlyInit disableProfileSaver: " + t.getMessage(), t);
        }
    }

    public static void startAsync(Context ctx) {
        if (ctx == null) return;
        if (!started.compareAndSet(false, true)) return;

        final Context appCtx = ctx.getApplicationContext() != null ? ctx.getApplicationContext() : ctx;

        MusicPlusBridge.setDelegate(new MusicPlusBridge.Delegate() {
            @Override
            public boolean isReady() {
                return ready;
            }

            @Override
            public void openPlayer() {
                MusicPlusHost.openPlayer();
            }

            @Override
            public void openSettings(BaseFragment hostFragment) {
                if (hostFragment != null) {
                    hostFragment.presentFragment(new PluginSettingsActivity());
                }
            }

            @Override
            public void dispatchMenuClick(String menuType, Map<String, Object> context) {
                MusicPlusHost.dispatchMenuClick(menuType, context);
            }

            @Override
            public boolean hasMenuItem(String menuType) {
                return ready;
            }
        });

        Thread initThread = new Thread(() -> initPython(appCtx), "MusicPlusInit");
        initThread.setDaemon(true);
        initThread.setPriority(Thread.NORM_PRIORITY - 1);
        initThread.start();
    }

    private static void initPython(Context appCtx) {
        try {
            FileLog.d("[MusicPlus] starting Python runtime...");
            if (!Python.isStarted()) {
                Python.start(new AndroidPlatform(appCtx));
            }
            Python py = Python.getInstance();
            PyObject mod = py.getModule("musicplus_bootstrap");
            bootstrapModule = mod;
            PyObject ok = mod.callAttr("start");
            ready = ok != null && ok.toBoolean();
            FileLog.d("[MusicPlus] bootstrap start() -> ready=" + ready);
        } catch (Throwable t) {
            ready = false;
            FileLog.e("[MusicPlus] failed to start MusicPlus: " + t.getMessage(), t);
        }
    }

    public static void openPlayer() {
        PyObject mod = bootstrapModule;
        if (mod == null || !ready) return;
        AndroidUtilities.runOnUIThread(() -> {
            try {
                mod.callAttr("open_player");
            } catch (Throwable t) {
                FileLog.e("[MusicPlus] openPlayer error: " + t.getMessage(), t);
            }
        });
    }

    public static void dispatchMenuClick(String menuType, Map<String, Object> context) {
        PyObject mod = bootstrapModule;
        if (mod == null || !ready) return;
        AndroidUtilities.runOnUIThread(() -> {
            try {
                mod.callAttr("dispatch_menu", menuType, context);
            } catch (Throwable t) {
                FileLog.e("[MusicPlus] dispatchMenuClick error: " + t.getMessage(), t);
            }
        });
    }

    public static List<PyObject> getSettingsItems() {
        PyObject mod = bootstrapModule;
        if (mod == null || !ready) return Collections.emptyList();
        try {
            PyObject res = mod.callAttr("get_settings_items");
            if (res == null) return Collections.emptyList();
            return res.asList();
        } catch (Throwable t) {
            FileLog.e("[MusicPlus] getSettingsItems error: " + t.getMessage(), t);
            return Collections.emptyList();
        }
    }

    public static void setActiveSettingsActivity(PluginSettingsActivity activity) {
        activeSettingsRef = new WeakReference<>(activity);
    }

    public static void clearActiveSettingsActivity(PluginSettingsActivity activity) {
        WeakReference<PluginSettingsActivity> ref = activeSettingsRef;
        if (ref != null && ref.get() == activity) {
            activeSettingsRef = null;
        }
    }

    public static void notifySettingsReload() {
        WeakReference<PluginSettingsActivity> ref = activeSettingsRef;
        PluginSettingsActivity act = ref != null ? ref.get() : null;
        if (act != null) {
            act.reloadSettingsList();
        }
    }

    private static SharedPreferences getPrefs() {
        Context ctx = ApplicationLoader.applicationContext;
        if (ctx == null) return null;
        return ctx.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
    }

    public static boolean getSettingBool(String key, boolean defVal) {
        PyObject mod = bootstrapModule;
        if (mod != null && ready) {
            try {
                PyObject v = mod.callAttr("get_setting", key, defVal);
                if (v != null) return v.toBoolean();
            } catch (Throwable ignored) {}
        }
        SharedPreferences prefs = getPrefs();
        return prefs != null ? prefs.getBoolean(key, defVal) : defVal;
    }

    public static int getSettingInt(String key, int defVal) {
        PyObject mod = bootstrapModule;
        if (mod != null && ready) {
            try {
                PyObject v = mod.callAttr("get_setting", key, defVal);
                if (v != null) return v.toInt();
            } catch (Throwable ignored) {}
        }
        SharedPreferences prefs = getPrefs();
        return prefs != null ? prefs.getInt(key, defVal) : defVal;
    }

    public static void setSettingValue(String key, Object value) {
        if ("chat_music_card".equals(key) && value instanceof Boolean) {
            PyHookBridge.setChatCardEnabled((Boolean) value);
        }
        PyObject mod = bootstrapModule;
        if (mod != null && ready) {
            try {
                mod.callAttr("set_setting", key, value);
                return;
            } catch (Throwable t) {
                FileLog.e("[MusicPlus] setSettingValue error: " + t.getMessage(), t);
            }
        }
        SharedPreferences prefs = getPrefs();
        if (prefs == null) return;
        SharedPreferences.Editor ed = prefs.edit();
        if (value instanceof Boolean) {
            ed.putBoolean(key, (Boolean) value);
        } else if (value instanceof Integer) {
            ed.putInt(key, (Integer) value);
        } else if (value != null) {
            ed.putString(key, value.toString());
        }
        ed.apply();
    }
}
