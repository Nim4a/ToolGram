package org.toolgram.musicplus;

import org.telegram.messenger.MessageObject;
import org.telegram.ui.ActionBar.BaseFragment;

import java.util.HashMap;
import java.util.Map;

/**
 * Callback bridge between ToolGram's Java UI layer (TMessagesProj) and the
 * MusicPlus runtime in TMessagesProj_App (Chaquopy + exteraHook).
 *
 * Registered by MusicPlusHost during app startup. All methods are safe no-ops
 * if MusicPlus has not finished initializing or is disabled.
 */
public final class MusicPlusBridge {

    public static final String MENU_MESSAGE_CONTEXT = "message_context_menu";
    public static final String MENU_CHAT_ACTION = "chat_action_menu";
    public static final String MENU_PROFILE_ACTION = "profile_action_menu";
    public static final String MENU_DRAWER = "drawer_menu";

    public interface Delegate {
        boolean isReady();
        void openPlayer();
        void openSettings(BaseFragment hostFragment);
        void dispatchMenuClick(String menuType, Map<String, Object> context);
        boolean hasMenuItem(String menuType);
    }

    private static volatile Delegate delegate;

    private MusicPlusBridge() {}

    public static void setDelegate(Delegate d) {
        delegate = d;
    }

    public static Delegate getDelegate() {
        return delegate;
    }

    public static boolean isReady() {
        Delegate d = delegate;
        return d != null && d.isReady();
    }

    public static void openPlayer() {
        Delegate d = delegate;
        if (d != null) {
            d.openPlayer();
        }
    }

    public static void openSettings(BaseFragment hostFragment) {
        Delegate d = delegate;
        if (d != null) {
            d.openSettings(hostFragment);
        }
    }

    public static void onMessageMenuClick(BaseFragment fragment, MessageObject message, long dialogId) {
        Delegate d = delegate;
        if (d == null) return;
        Map<String, Object> ctx = new HashMap<>();
        if (message != null) ctx.put("message", message);
        if (dialogId != 0) ctx.put("dialog_id", dialogId);
        if (fragment != null) ctx.put("fragment", fragment);
        d.dispatchMenuClick(MENU_MESSAGE_CONTEXT, ctx);
    }

    public static void onChatMenuClick(BaseFragment fragment, long dialogId, long topicId) {
        Delegate d = delegate;
        if (d == null) return;
        Map<String, Object> ctx = new HashMap<>();
        if (dialogId != 0) ctx.put("dialog_id", dialogId);
        if (topicId != 0) ctx.put("topic_id", topicId);
        if (fragment != null) ctx.put("fragment", fragment);
        d.dispatchMenuClick(MENU_CHAT_ACTION, ctx);
    }

    public static void onProfileMenuClick(BaseFragment fragment, long dialogId, long userId, Object user) {
        Delegate d = delegate;
        if (d == null) return;
        Map<String, Object> ctx = new HashMap<>();
        if (dialogId != 0) ctx.put("dialog_id", dialogId);
        if (userId != 0) {
            ctx.put("user_id", userId);
            ctx.put("userId", userId);
        }
        if (user != null) ctx.put("user", user);
        if (fragment != null) ctx.put("fragment", fragment);
        d.dispatchMenuClick(MENU_PROFILE_ACTION, ctx);
    }
}
