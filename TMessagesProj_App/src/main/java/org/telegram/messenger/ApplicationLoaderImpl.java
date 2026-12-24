package org.telegram.messenger;

import org.telegram.messenger.regular.BuildConfig;
import org.toolgram.musicplus.MusicPlusHost;

public class ApplicationLoaderImpl extends ApplicationLoader {
    @Override
    protected String onGetApplicationId() {
        return BuildConfig.APPLICATION_ID;
    }

    @Override
    public void onCreate() {
        super.onCreate();
        if (!org.telegram.utils.twidget.WidgetEngineService.isEngineProcess()) {
            MusicPlusHost.earlyInit();
            MusicPlusHost.startAsync(this);
        }
    }
}
