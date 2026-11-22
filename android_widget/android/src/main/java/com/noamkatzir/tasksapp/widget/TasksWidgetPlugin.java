package com.noamkatzir.tasksapp.widget;

import android.content.Context;
import android.os.FileObserver;
import android.os.Handler;
import android.os.Looper;

import io.flutter.embedding.engine.plugins.FlutterPlugin;

public final class TasksWidgetPlugin implements FlutterPlugin {
    private final Handler handler = new Handler(Looper.getMainLooper());
    private FileObserver observer;

    @Override
    @SuppressWarnings("deprecation")
    public void onAttachedToEngine(FlutterPluginBinding binding) {
        Context context = binding.getApplicationContext();
        observer = new FileObserver(WidgetData.directory(context).getPath(), FileObserver.MOVED_TO) {
            @Override
            public void onEvent(int event, String path) {
                if (WidgetData.SNAPSHOT.equals(path)) {
                    handler.post(() -> TasksWidgetProvider.updateAll(context));
                }
            }
        };
        observer.startWatching();
        TasksWidgetProvider.updateAll(context);
    }

    @Override
    public void onDetachedFromEngine(FlutterPluginBinding binding) {
        if (observer != null) {
            observer.stopWatching();
            observer = null;
        }
        handler.removeCallbacksAndMessages(null);
    }
}
