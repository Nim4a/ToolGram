package org.telegram.messenger;

import android.content.Context;
import android.content.SharedPreferences;
import android.text.TextUtils;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * ToolGram: Persistent local store for unlimited pinned dialogs, unlimited folders,
 * unlimited chats/pins inside folders, and unlimited pinned Saved Messages dialogs.
 *
 * Telegram servers enforce hard account-tier caps (e.g. PINNED_DIALOGS_TOO_MUCH,
 * DIALOG_FILTERS_TOO_MUCH, FILTER_INCLUDE_TOO_MUCH) and drop excess items on subsequent
 * syncs (getPinnedDialogs, getDialogs, getDialogFilters, getSavedDialogs).
 * This store persists local pins, local folder ids, local folder pins/alwaysShow,
 * and local saved-dialog pins per account so server syncs never wipe them.
 */
public final class ToolGramLocalLimits {

    public static final int UNLIMITED = 10000;

    private static final String PREF_PREFIX = "toolgram_local_limits_";
    private static final String KEY_LOCAL_PINS_PREFIX = "local_pins_f_";
    private static final String KEY_LOCAL_FOLDERS = "local_folders";
    private static final String KEY_LOCAL_FILTER_PINS_PREFIX = "local_filter_pins_";
    private static final String KEY_LOCAL_FILTER_ALWAYS_PREFIX = "local_filter_always_";
    private static final String KEY_LOCAL_SAVED_PINS = "local_saved_pins";

    private static final Object LOCK = new Object();

    // TOOLGRAM perf: in-memory parsed cache of the prefs values below. Without it
    // every isLocalPinned()/isLocalFolder() call re-read and re-parses the whole
    // stored string, which in dialogs loops costs O(dialogs * pins) and makes the
    // app sluggish. Writes replace the cached entry; readers only look up.
    private static final HashMap<String, Object> CACHE = new HashMap<>();

    private static String cacheKey(int account, String key) {
        return account + ":" + key;
    }

    private static void cachePut(int account, String key, Object value) {
        CACHE.put(cacheKey(account, key), value);
    }

    private static void cacheRemove(int account, String key) {
        CACHE.remove(cacheKey(account, key));
    }

    @SuppressWarnings("unchecked")
    private static LinkedHashMap<Long, Integer> cachedLongIntMap(int account, String key) {
        Object cached = CACHE.get(cacheKey(account, key));
        if (cached instanceof LinkedHashMap) {
            return (LinkedHashMap<Long, Integer>) cached;
        }
        LinkedHashMap<Long, Integer> map = readLongIntMap(getPrefs(account), key);
        cachePut(account, key, map);
        return map;
    }

    @SuppressWarnings("unchecked")
    private static ArrayList<Long> cachedLongList(int account, String key) {
        Object cached = CACHE.get(cacheKey(account, key));
        if (cached instanceof ArrayList) {
            return (ArrayList<Long>) cached;
        }
        ArrayList<Long> list = readLongList(getPrefs(account), key);
        cachePut(account, key, list);
        return list;
    }

    private static HashSet<String> cachedFolderSet(int account, String key) {
        Object cached = CACHE.get(cacheKey(account, key));
        if (cached instanceof HashSet) {
            return (HashSet<String>) cached;
        }
        Set<String> raw = getPrefs(account).getStringSet(key, null);
        HashSet<String> set = raw != null ? new HashSet<>(raw) : new HashSet<>();
        cachePut(account, key, set);
        return set;
    }

    private ToolGramLocalLimits() {
    }

    private static SharedPreferences getPrefs(int account) {
        return ApplicationLoader.applicationContext.getSharedPreferences(PREF_PREFIX + account, Context.MODE_PRIVATE);
    }

    // -------------------------------------------------------------------------
    // Local pinned dialogs (folderId == 0 main list, folderId == 1 archive)
    // Stored as "did:pinnedNum,did:pinnedNum,..."
    // -------------------------------------------------------------------------

    private static LinkedHashMap<Long, Integer> readLongIntMap(SharedPreferences prefs, String key) {
        LinkedHashMap<Long, Integer> map = new LinkedHashMap<>();
        String raw = prefs.getString(key, null);
        if (TextUtils.isEmpty(raw)) {
            return map;
        }
        String[] parts = raw.split(",");
        for (String part : parts) {
            if (TextUtils.isEmpty(part)) {
                continue;
            }
            int sep = part.indexOf(':');
            try {
                if (sep > 0) {
                    long did = Long.parseLong(part.substring(0, sep));
                    int num = Integer.parseInt(part.substring(sep + 1));
                    map.put(did, num);
                } else {
                    long did = Long.parseLong(part);
                    map.put(did, 1);
                }
            } catch (Exception ignored) {
            }
        }
        return map;
    }

    private static void writeLongIntMap(int account, String key, Map<Long, Integer> map) {
        SharedPreferences prefs = getPrefs(account);
        if (map == null || map.isEmpty()) {
            prefs.edit().remove(key).apply();
            cacheRemove(account, key);
            return;
        }
        StringBuilder sb = new StringBuilder();
        for (Map.Entry<Long, Integer> e : map.entrySet()) {
            if (sb.length() > 0) {
                sb.append(',');
            }
            sb.append(e.getKey()).append(':').append(e.getValue());
        }
        prefs.edit().putString(key, sb.toString()).apply();
        cachePut(account, key, new LinkedHashMap<>(map));
    }

    private static ArrayList<Long> readLongList(SharedPreferences prefs, String key) {
        ArrayList<Long> list = new ArrayList<>();
        String raw = prefs.getString(key, null);
        if (TextUtils.isEmpty(raw)) {
            return list;
        }
        String[] parts = raw.split(",");
        for (String part : parts) {
            if (TextUtils.isEmpty(part)) {
                continue;
            }
            try {
                long v = Long.parseLong(part);
                if (!list.contains(v)) {
                    list.add(v);
                }
            } catch (Exception ignored) {
            }
        }
        return list;
    }

    private static void writeLongList(int account, String key, List<Long> list) {
        SharedPreferences prefs = getPrefs(account);
        if (list == null || list.isEmpty()) {
            prefs.edit().remove(key).apply();
            cacheRemove(account, key);
            return;
        }
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < list.size(); i++) {
            if (i > 0) {
                sb.append(',');
            }
            sb.append(list.get(i));
        }
        prefs.edit().putString(key, sb.toString()).apply();
        cachePut(account, key, new ArrayList<>(list));
    }

    public static void setLocalPinned(int account, int folderId, long dialogId, boolean pinned, int pinnedNum) {
        if (dialogId == 0 || DialogObject.isFolderDialogId(dialogId)) {
            return;
        }
        synchronized (LOCK) {
            SharedPreferences prefs = getPrefs(account);
            String key = KEY_LOCAL_PINS_PREFIX + folderId;
            LinkedHashMap<Long, Integer> map = new LinkedHashMap<>(cachedLongIntMap(account, key));
            if (pinned) {
                map.put(dialogId, pinnedNum > 0 ? pinnedNum : 1);
            } else {
                map.remove(dialogId);
            }
            writeLongIntMap(account, key, map);
        }
    }

    public static void removeLocalPinnedAllFolders(int account, long dialogId) {
        if (dialogId == 0) {
            return;
        }
        setLocalPinned(account, 0, dialogId, false, 0);
        setLocalPinned(account, 1, dialogId, false, 0);
    }

    public static void saveLocalPinnedOrder(int account, int folderId, List<Long> dids, List<Integer> pinnedNums) {
        if (dids == null || pinnedNums == null) {
            return;
        }
        synchronized (LOCK) {
            SharedPreferences prefs = getPrefs(account);
            String key = KEY_LOCAL_PINS_PREFIX + folderId;
            LinkedHashMap<Long, Integer> map = new LinkedHashMap<>();
            int n = Math.min(dids.size(), pinnedNums.size());
            for (int i = 0; i < n; i++) {
                long did = dids.get(i);
                int num = pinnedNums.get(i);
                if (did != 0 && !DialogObject.isFolderDialogId(did) && num > 0) {
                    map.put(did, num);
                }
            }
            writeLongIntMap(account, key, map);
        }
    }

    public static boolean isLocalPinned(int account, int folderId, long dialogId) {
        synchronized (LOCK) {
            return cachedLongIntMap(account, KEY_LOCAL_PINS_PREFIX + folderId).containsKey(dialogId);
        }
    }

    public static int getLocalPinnedNum(int account, int folderId, long dialogId) {
        synchronized (LOCK) {
            Integer val = cachedLongIntMap(account, KEY_LOCAL_PINS_PREFIX + folderId).get(dialogId);
            return val != null ? val : 0;
        }
    }

    public static LinkedHashMap<Long, Integer> getLocalPinnedMap(int account, int folderId) {
        synchronized (LOCK) {
            return new LinkedHashMap<>(cachedLongIntMap(account, KEY_LOCAL_PINS_PREFIX + folderId));
        }
    }

    // -------------------------------------------------------------------------
    // Local folders (ids created/kept locally when server rejects DIALOG_FILTERS_TOO_MUCH
    // or FILTER_INCLUDE_TOO_MUCH)
    // -------------------------------------------------------------------------

    public static void markLocalFolder(int account, int filterId, boolean isLocal) {
        if (filterId <= 0) {
            return;
        }
        synchronized (LOCK) {
            HashSet<String> copy = new HashSet<>(cachedFolderSet(account, KEY_LOCAL_FOLDERS));
            String s = String.valueOf(filterId);
            if (isLocal) {
                copy.add(s);
            } else {
                copy.remove(s);
            }
            getPrefs(account).edit().putStringSet(KEY_LOCAL_FOLDERS, copy).apply();
            cachePut(account, KEY_LOCAL_FOLDERS, copy);
        }
    }

    public static boolean isLocalFolder(int account, int filterId) {
        if (filterId <= 0) {
            return false;
        }
        synchronized (LOCK) {
            return cachedFolderSet(account, KEY_LOCAL_FOLDERS).contains(String.valueOf(filterId));
        }
    }

    public static void removeLocalFolderData(int account, int filterId) {
        if (filterId <= 0) {
            return;
        }
        synchronized (LOCK) {
            markLocalFolder(account, filterId, false);
            getPrefs(account).edit()
                    .remove(KEY_LOCAL_FILTER_PINS_PREFIX + filterId)
                    .remove(KEY_LOCAL_FILTER_ALWAYS_PREFIX + filterId)
                    .apply();
            cacheRemove(account, KEY_LOCAL_FILTER_PINS_PREFIX + filterId);
            cacheRemove(account, KEY_LOCAL_FILTER_ALWAYS_PREFIX + filterId);
        }
    }

    // -------------------------------------------------------------------------
    // Local pins & extra alwaysShow peers inside a server-backed folder
    // -------------------------------------------------------------------------

    public static void saveLocalFilterPins(int account, int filterId, org.telegram.messenger.support.LongSparseIntArray pinnedDialogs) {
        if (filterId <= 0) {
            return;
        }
        synchronized (LOCK) {
            SharedPreferences prefs = getPrefs(account);
            String key = KEY_LOCAL_FILTER_PINS_PREFIX + filterId;
            LinkedHashMap<Long, Integer> map = new LinkedHashMap<>();
            if (pinnedDialogs != null) {
                for (int i = 0, n = pinnedDialogs.size(); i < n; i++) {
                    long did = pinnedDialogs.keyAt(i);
                    int idx = pinnedDialogs.valueAt(i);
                    if (!DialogObject.isEncryptedDialog(did)) {
                        map.put(did, idx);
                    }
                }
            }
            writeLongIntMap(account, key, map);
        }
    }

    public static LinkedHashMap<Long, Integer> getLocalFilterPins(int account, int filterId) {
        if (filterId <= 0) {
            return new LinkedHashMap<>();
        }
        synchronized (LOCK) {
            return new LinkedHashMap<>(cachedLongIntMap(account, KEY_LOCAL_FILTER_PINS_PREFIX + filterId));
        }
    }

    public static void saveLocalFilterAlwaysShow(int account, int filterId, List<Long> alwaysShow) {
        if (filterId <= 0) {
            return;
        }
        synchronized (LOCK) {
            writeLongList(account, KEY_LOCAL_FILTER_ALWAYS_PREFIX + filterId, alwaysShow);
        }
    }

    public static ArrayList<Long> getLocalFilterAlwaysShow(int account, int filterId) {
        if (filterId <= 0) {
            return new ArrayList<>();
        }
        synchronized (LOCK) {
            return new ArrayList<>(cachedLongList(account, KEY_LOCAL_FILTER_ALWAYS_PREFIX + filterId));
        }
    }

    // -------------------------------------------------------------------------
    // Local Saved Messages pinned dialogs
    // -------------------------------------------------------------------------

    public static void saveLocalSavedPins(int account, List<Long> orderedDialogIds) {
        synchronized (LOCK) {
            writeLongList(account, KEY_LOCAL_SAVED_PINS, orderedDialogIds);
        }
    }

    public static ArrayList<Long> getLocalSavedPins(int account) {
        synchronized (LOCK) {
            return new ArrayList<>(cachedLongList(account, KEY_LOCAL_SAVED_PINS));
        }
    }

    // -------------------------------------------------------------------------
    // Helper: check if a TL_error is a pin/folder server limit error
    // -------------------------------------------------------------------------

    public static boolean isFolderLimitError(String errText) {
        if (TextUtils.isEmpty(errText)) {
            return false;
        }
        return "DIALOG_FILTERS_TOO_MUCH".equals(errText)
                || "FILTERS_TOO_MUCH".equals(errText)
                || "FILTER_INCLUDE_TOO_MUCH".equals(errText)
                || "FILTER_EXCLUDE_TOO_MUCH".equals(errText)
                || "PINNED_DIALOGS_TOO_MUCH".equals(errText)
                || "PINNED_IN_FOLDER_TOO_MUCH".equals(errText);
    }

    public static void clearAccount(int account) {
        synchronized (LOCK) {
            getPrefs(account).edit().clear().apply();
            String prefix = cacheKey(account, "");
            java.util.Iterator<String> it = CACHE.keySet().iterator();
            while (it.hasNext()) {
                if (it.next().startsWith(prefix)) {
                    it.remove();
                }
            }
        }
    }
}
