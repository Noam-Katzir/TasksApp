package com.noamkatzir.tasksapp.widget;

import android.app.Activity;
import android.app.AlertDialog;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProviderInfo;
import android.content.ComponentName;
import android.content.Intent;
import android.os.Bundle;

import org.json.JSONArray;
import org.json.JSONObject;

public final class WidgetConfigActivity extends Activity {
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        int widgetId = getIntent().getIntExtra(
                AppWidgetManager.EXTRA_APPWIDGET_ID, AppWidgetManager.INVALID_APPWIDGET_ID);
        Intent result = new Intent().putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, widgetId);
        setResult(RESULT_CANCELED, result);

        AppWidgetManager manager = AppWidgetManager.getInstance(this);
        AppWidgetProviderInfo info = manager.getAppWidgetInfo(widgetId);
        if (info == null || !new ComponentName(this, TasksWidgetProvider.class).equals(info.provider)) {
            finish();
            return;
        }

        JSONArray lists = WidgetData.lists(this);
        AlertDialog.Builder dialog = new AlertDialog.Builder(this)
                .setTitle(R.string.tasks_widget_configure)
                .setOnCancelListener(ignored -> finish());
        if (lists.length() == 0) {
            dialog.setMessage(R.string.tasks_widget_setup)
                    .setPositiveButton(android.R.string.ok, (ignored, which) -> finish())
                    .show();
            return;
        }

        String[] names = new String[lists.length()];
        long[] ids = new long[lists.length()];
        long selected = WidgetData.selection(this, widgetId);
        int checked = -1;
        for (int index = 0; index < lists.length(); index++) {
            JSONObject list = lists.optJSONObject(index);
            names[index] = list.optString("name");
            ids[index] = list.optLong("id");
            if (ids[index] == selected) {
                checked = index;
            }
        }
        dialog.setSingleChoiceItems(names, checked, (choice, index) -> {
            WidgetData.select(this, widgetId, ids[index]);
            TasksWidgetProvider.update(this, manager, widgetId);
            setResult(RESULT_OK, result);
            choice.dismiss();
            finish();
        }).setNegativeButton(android.R.string.cancel, (ignored, which) -> finish()).show();
    }
}
