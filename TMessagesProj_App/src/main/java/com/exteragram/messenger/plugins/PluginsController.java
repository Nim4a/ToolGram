package com.exteragram.messenger.plugins;

import java.util.Collections;
import java.util.HashMap;
import java.util.Map;

/**
 * Minimal shim so MusicPlus's _present_plugin_settings() lookup
 * (`PluginsController.getInstance().plugins.get("aj_music_plus")`) resolves cleanly
 * inside ToolGram without modifying upstream MusicPlus code.
 */
public final class PluginsController {

    private static final PluginsController INSTANCE = new PluginsController();

    public static final class PluginEntry {
        public final String id;
        public final String name;

        public PluginEntry(String id, String name) {
            this.id = id;
            this.name = name;
        }
    }

    public final Map<String, PluginEntry> plugins;

    private PluginsController() {
        Map<String, PluginEntry> map = new HashMap<>();
        map.put("aj_music_plus", new PluginEntry("aj_music_plus", "Music +"));
        this.plugins = Collections.unmodifiableMap(map);
    }

    public static PluginsController getInstance() {
        return INSTANCE;
    }

    public boolean openPluginSettings(String pluginId) {
        if ("aj_music_plus".equals(pluginId)) {
            org.telegram.ui.ActionBar.BaseFragment last = org.telegram.ui.LaunchActivity.getSafeLastFragment();
            if (last != null) {
                last.presentFragment(new com.exteragram.messenger.plugins.ui.PluginSettingsActivity());
                return true;
            }
        }
        return false;
    }
}
