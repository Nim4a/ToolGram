package com.exteragram.messenger.plugins.ui;

import android.content.Context;
import android.text.TextUtils;
import android.view.View;

import com.chaquo.python.PyObject;

import org.telegram.messenger.AndroidUtilities;
import org.telegram.messenger.FileLog;
import org.telegram.messenger.LocaleController;
import org.telegram.ui.ActionBar.AlertDialog;
import org.telegram.ui.Components.UItem;
import org.telegram.ui.Components.UniversalAdapter;
import org.telegram.ui.Components.UniversalFragment;
import org.toolgram.musicplus.MusicPlusHost;

import java.util.ArrayList;
import java.util.List;

/**
 * Native Telegram UniversalFragment that renders Music+'s create_settings() list
 * (Header, Switch, Selector, Text, Divider). Lives in com.exteragram.messenger.plugins.ui
 * so MusicPlus's own `fragment.presentFragment(PluginSettingsActivity(installed))` works
 * directly as well as from ToolGram's Settings menu.
 */
public class PluginSettingsActivity extends UniversalFragment {

    private static final class SettingRow {
        final int id;
        final String type;
        final String key;
        final String text;
        final String subtext;
        final int iconResId;
        final boolean accent;
        final boolean red;
        final boolean boolValue;
        final int intValue;
        final List<String> items;
        final PyObject pyObj;

        SettingRow(int id, String type, String key, String text, String subtext,
                   int iconResId, boolean accent, boolean red,
                   boolean boolValue, int intValue, List<String> items, PyObject pyObj) {
            this.id = id;
            this.type = type;
            this.key = key;
            this.text = text;
            this.subtext = subtext;
            this.iconResId = iconResId;
            this.accent = accent;
            this.red = red;
            this.boolValue = boolValue;
            this.intValue = intValue;
            this.items = items;
            this.pyObj = pyObj;
        }
    }

    private final List<SettingRow> rows = new ArrayList<>();

    public PluginSettingsActivity() {
        super();
    }

    public PluginSettingsActivity(Object pluginEntry) {
        super();
    }

    @Override
    protected CharSequence getTitle() {
        return "Music +";
    }

    @Override
    public boolean onFragmentCreate() {
        boolean ok = super.onFragmentCreate();
        MusicPlusHost.setActiveSettingsActivity(this);
        return ok;
    }

    @Override
    public void onFragmentDestroy() {
        MusicPlusHost.clearActiveSettingsActivity(this);
        super.onFragmentDestroy();
    }

    public void reloadSettingsList() {
        AndroidUtilities.runOnUIThread(() -> {
            if (listView != null && listView.adapter != null) {
                listView.adapter.update(true);
            }
        });
    }

    @Override
    protected void fillItems(ArrayList<UItem> items, UniversalAdapter adapter) {
        rows.clear();
        List<PyObject> pySettings = MusicPlusHost.getSettingsItems();
        if (pySettings == null || pySettings.isEmpty()) {
            items.add(UItem.asShadow("Music + is initializing..."));
            return;
        }

        Context ctx = getContext();
        int nextId = 1000;
        for (PyObject obj : pySettings) {
            if (obj == null) continue;
            try {
                String type = getStr(obj, "type", "");
                String key = getStr(obj, "key", "");
                String text = getStr(obj, "text", "");
                String subtext = getStr(obj, "subtext", "");
                String iconName = getStr(obj, "icon", "");
                boolean accent = getBool(obj, "accent", false);
                boolean red = getBool(obj, "red", false);
                int iconResId = resolveIcon(ctx, iconName);
                int rowId = nextId++;

                if ("header".equals(type)) {
                    items.add(UItem.asHeader(text));
                } else if ("divider".equals(type)) {
                    items.add(UItem.asShadow(TextUtils.isEmpty(text) ? null : text));
                } else if ("switch".equals(type)) {
                    boolean defVal = getBool(obj, "default", false);
                    boolean curVal = MusicPlusHost.getSettingBool(key, defVal);
                    SettingRow row = new SettingRow(rowId, type, key, text, subtext, iconResId, accent, red, curVal, 0, null, obj);
                    rows.add(row);
                    if (!TextUtils.isEmpty(subtext)) {
                        items.add(UItem.asButtonCheck(rowId, text, subtext).setChecked(curVal));
                    } else {
                        items.add(UItem.asCheck(rowId, text).setChecked(curVal));
                    }
                } else if ("selector".equals(type)) {
                    int defVal = getInt(obj, "default", 0);
                    int curVal = MusicPlusHost.getSettingInt(key, defVal);
                    List<String> choices = getStringList(obj, "items");
                    if (curVal < 0 || curVal >= choices.size()) {
                        curVal = 0;
                    }
                    String chosen = choices.isEmpty() ? "" : choices.get(curVal);
                    SettingRow row = new SettingRow(rowId, type, key, text, subtext, iconResId, accent, red, false, curVal, choices, obj);
                    rows.add(row);
                    UItem ui;
                    if (iconResId != 0) {
                        ui = UItem.asButton(rowId, iconResId, text, chosen);
                    } else {
                        ui = UItem.asButton(rowId, text, chosen);
                    }
                    items.add(ui);
                    if (!TextUtils.isEmpty(subtext)) {
                        items.add(UItem.asShadow(subtext));
                    }
                } else if ("text".equals(type)) {
                    SettingRow row = new SettingRow(rowId, type, key, text, subtext, iconResId, accent, red, false, 0, null, obj);
                    rows.add(row);
                    UItem ui;
                    if (iconResId != 0) {
                        ui = UItem.asButton(rowId, iconResId, text);
                    } else {
                        ui = UItem.asButton(rowId, text);
                    }
                    if (red) {
                        ui.red();
                    } else if (accent) {
                        ui.accent();
                    }
                    items.add(ui);
                    if (!TextUtils.isEmpty(subtext)) {
                        items.add(UItem.asShadow(subtext));
                    }
                }
            } catch (Throwable t) {
                FileLog.e("[MusicPlus settings] row build error: " + t.getMessage(), t);
            }
        }
        items.add(UItem.asShadow("Music + v2.0.1 — integrated in ToolGram"));
    }

    @Override
    protected void onClick(UItem item, View view, int position, float x, float y) {
        SettingRow row = findRow(item.id);
        if (row == null) return;
        try {
            if ("switch".equals(row.type)) {
                boolean newVal = !row.boolValue;
                MusicPlusHost.setSettingValue(row.key, newVal);
                invokeCallback(row.pyObj, "on_change", newVal);
                reloadSettingsList();
            } else if ("selector".equals(row.type)) {
                showSelectorDialog(row);
            } else if ("text".equals(row.type)) {
                boolean clicked = invokeCallback(row.pyObj, "on_click", view);
                if (!clicked && hasAttr(row.pyObj, "create_sub_fragment")) {
                    try {
                        PyObject sub = row.pyObj.get("create_sub_fragment");
                        if (sub != null) {
                            PyObject frag = sub.call();
                            if (frag != null) {
                                Object javaFrag = frag.toJava(Object.class);
                                if (javaFrag instanceof org.telegram.ui.ActionBar.BaseFragment) {
                                    presentFragment((org.telegram.ui.ActionBar.BaseFragment) javaFrag);
                                }
                            }
                        }
                    } catch (Throwable t) {
                        FileLog.e("[MusicPlus settings] subfragment error: " + t.getMessage(), t);
                    }
                }
            }
        } catch (Throwable t) {
            FileLog.e("[MusicPlus settings] onClick error: " + t.getMessage(), t);
        }
    }

    @Override
    protected boolean onLongClick(UItem item, View view, int position, float x, float y) {
        SettingRow row = findRow(item.id);
        if (row == null) return false;
        return invokeCallback(row.pyObj, "on_long_click", view);
    }

    private void showSelectorDialog(SettingRow row) {
        Context ctx = getParentActivity();
        if (ctx == null || row.items == null || row.items.isEmpty()) return;
        CharSequence[] arr = row.items.toArray(new CharSequence[0]);
        AlertDialog.Builder builder = new AlertDialog.Builder(ctx, getResourceProvider());
        builder.setTitle(row.text);
        builder.setItems(arr, (dialog, which) -> {
            MusicPlusHost.setSettingValue(row.key, which);
            invokeCallback(row.pyObj, "on_change", which);
            reloadSettingsList();
        });
        builder.setNegativeButton(LocaleController.getString(org.telegram.messenger.R.string.Cancel), null);
        showDialog(builder.create());
    }

    private SettingRow findRow(int id) {
        for (SettingRow r : rows) {
            if (r.id == id) return r;
        }
        return null;
    }

    private static boolean hasAttr(PyObject obj, String attr) {
        if (obj == null) return false;
        try {
            return obj.containsKey(attr) && obj.get(attr) != null;
        } catch (Throwable ignored) {
            return false;
        }
    }

    private static boolean invokeCallback(PyObject obj, String attr, Object arg) {
        if (obj == null) return false;
        try {
            PyObject fn = obj.get(attr);
            if (fn == null) return false;
            try {
                fn.call(arg);
            } catch (Throwable t) {
                try {
                    fn.call();
                } catch (Throwable t2) {
                    FileLog.e("[MusicPlus settings] callback " + attr + " failed: " + t2.getMessage(), t2);
                }
            }
            return true;
        } catch (Throwable t) {
            FileLog.e("[MusicPlus settings] callback lookup " + attr + " failed: " + t.getMessage(), t);
            return false;
        }
    }

    private static String getStr(PyObject obj, String attr, String def) {
        try {
            PyObject v = obj.get(attr);
            return v == null ? def : v.toString();
        } catch (Throwable ignored) {
            return def;
        }
    }

    private static boolean getBool(PyObject obj, String attr, boolean def) {
        try {
            PyObject v = obj.get(attr);
            return v == null ? def : v.toBoolean();
        } catch (Throwable ignored) {
            return def;
        }
    }

    private static int getInt(PyObject obj, String attr, int def) {
        try {
            PyObject v = obj.get(attr);
            return v == null ? def : v.toInt();
        } catch (Throwable ignored) {
            return def;
        }
    }

    private static List<String> getStringList(PyObject obj, String attr) {
        List<String> out = new ArrayList<>();
        try {
            PyObject v = obj.get(attr);
            if (v != null) {
                for (PyObject item : v.asList()) {
                    out.add(item == null ? "" : item.toString());
                }
            }
        } catch (Throwable ignored) {}
        return out;
    }

    private static int resolveIcon(Context ctx, String iconName) {
        if (ctx == null || TextUtils.isEmpty(iconName)) return 0;
        try {
            return ctx.getResources().getIdentifier(iconName, "drawable", ctx.getPackageName());
        } catch (Throwable ignored) {
            return 0;
        }
    }
}
