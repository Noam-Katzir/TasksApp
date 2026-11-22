package com.noamkatzir.tasksapp.widget;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.widget.RemoteViews;

import org.json.JSONArray;
import org.json.JSONObject;

public final class TasksWidgetProvider extends AppWidgetProvider {
    static void updateAll(Context context) {
        AppWidgetManager manager = AppWidgetManager.getInstance(context);
        int[] widgetIds = manager.getAppWidgetIds(new ComponentName(context, TasksWidgetProvider.class));
        update(context, manager, widgetIds);
    }

    @Override
    public void onUpdate(Context context, AppWidgetManager manager, int[] widgetIds) {
        update(context, manager, widgetIds);
    }

    @Override
    public void onDeleted(Context context, int[] widgetIds) {
        WidgetData.remove(context, widgetIds);
    }

    @Override
    public void onRestored(Context context, int[] oldIds, int[] newIds) {
        long[] selections = new long[oldIds.length];
        for (int index = 0; index < oldIds.length; index++) {
            selections[index] = WidgetData.selection(context, oldIds[index]);
        }
        WidgetData.remove(context, oldIds);
        for (int index = 0; index < newIds.length; index++) {
            if (selections[index] > 0) {
                WidgetData.select(context, newIds[index], selections[index]);
            }
        }
    }

    @SuppressWarnings("deprecation")
    static void update(Context context, AppWidgetManager manager, int... widgetIds) {
        if (widgetIds.length == 0) {
            return;
        }
        JSONArray lists = WidgetData.lists(context);
        for (int widgetId : widgetIds) {
            JSONObject list = WidgetData.selected(lists, WidgetData.selection(context, widgetId));
            RemoteViews views = new RemoteViews(context.getPackageName(), R.layout.tasks_widget);
            boolean dark = WidgetData.dark(context);
            views.setInt(R.id.tasks_widget_root, "setBackgroundResource",
                    dark ? R.drawable.tasks_widget_dark : R.drawable.tasks_widget_background);
            views.setTextColor(R.id.tasks_widget_title, dark ? 0xFFF0EDFF : 0xFF24204A);
            views.setTextColor(R.id.tasks_widget_empty, dark ? 0xFFCBC5DD : 0xFF524C6B);
            if (list != null) {
                views.setTextViewText(R.id.tasks_widget_title, list.optString("name"));
            }
            int emptyText = list != null ? R.string.tasks_widget_empty
                    : lists.length() == 0 ? R.string.tasks_widget_setup : R.string.tasks_widget_missing;
            views.setTextViewText(R.id.tasks_widget_empty, context.getText(emptyText));
            views.setEmptyView(R.id.tasks_widget_rows, R.id.tasks_widget_empty);

            Intent settings = new Intent(context, WidgetConfigActivity.class)
                    .setAction(AppWidgetManager.ACTION_APPWIDGET_CONFIGURE)
                    .putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, widgetId);
            views.setOnClickPendingIntent(R.id.tasks_widget_settings, PendingIntent.getActivity(
                    context, widgetId, settings, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT));

            Intent service = new Intent(context, WidgetRowsService.class)
                    .setData(Uri.parse("tasksapp-widget://rows/" + widgetId))
                    .putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, widgetId);
            views.setRemoteAdapter(R.id.tasks_widget_rows, service);
            int flags = PendingIntent.FLAG_UPDATE_CURRENT;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                flags |= PendingIntent.FLAG_MUTABLE;
            }
            Intent openTask = new Intent(context, WidgetTaskActivity.class);
            views.setPendingIntentTemplate(R.id.tasks_widget_rows,
                    PendingIntent.getActivity(context, widgetId, openTask, flags));

            manager.updateAppWidget(widgetId, views);
            manager.notifyAppWidgetViewDataChanged(widgetId, R.id.tasks_widget_rows);
        }
    }
}
