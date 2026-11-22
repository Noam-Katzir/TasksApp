package com.noamkatzir.tasksapp.widget;

import android.content.Context;
import android.content.SharedPreferences;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;

final class WidgetData {
    static final String SNAPSHOT = "tasksapp-widget.json";
    static final String TASK_ID = "com.noamkatzir.tasksapp.widget.TASK_ID";
    static final String LIST_ID = "com.noamkatzir.tasksapp.widget.LIST_ID";
    private static final String SETTINGS = "tasksapp_widget_settings";

    private WidgetData() {}

    static File directory(Context context) {
        // Same directory used by Flutter PathUtils.getDataDirectory and path_provider.
        return context.getDir("flutter", Context.MODE_PRIVATE);
    }

    static JSONObject snapshot(Context context) {
        File file = new File(directory(context), SNAPSHOT);
        if (!file.isFile()) {
            return new JSONObject();
        }
        try (FileInputStream input = new FileInputStream(file);
             ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[8192];
            int length;
            while ((length = input.read(buffer)) != -1) {
                output.write(buffer, 0, length);
            }
            String data = new String(output.toByteArray(), StandardCharsets.UTF_8);
            return new JSONObject(data);
        } catch (IOException | JSONException error) {
            Log.w("TasksAppWidget", "Could not read the widget snapshot", error);
            return new JSONObject();
        }
    }

    static JSONArray lists(Context context) {
        JSONArray lists = snapshot(context).optJSONArray("lists");
        return lists == null ? new JSONArray() : lists;
    }

    static boolean dark(Context context) {
        String mode = snapshot(context).optString("theme", "system");
        if (mode.equals("dark")) {
            return true;
        }
        if (mode.equals("light")) {
            return false;
        }
        return (context.getResources().getConfiguration().uiMode
                & android.content.res.Configuration.UI_MODE_NIGHT_MASK)
                == android.content.res.Configuration.UI_MODE_NIGHT_YES;
    }

    static JSONObject selected(JSONArray lists, long listId) {
        for (int index = 0; index < lists.length(); index++) {
            JSONObject list = lists.optJSONObject(index);
            if (list != null && list.optLong("id", -1) == listId) {
                return list;
            }
        }
        return null;
    }

    private static SharedPreferences settings(Context context) {
        return context.getSharedPreferences(SETTINGS, Context.MODE_PRIVATE);
    }

    static long selection(Context context, int widgetId) {
        return settings(context).getLong(Integer.toString(widgetId), -1);
    }

    static void select(Context context, int widgetId, long listId) {
        settings(context).edit().putLong(Integer.toString(widgetId), listId).apply();
    }

    static void remove(Context context, int[] widgetIds) {
        SharedPreferences.Editor edit = settings(context).edit();
        for (int id : widgetIds) {
            edit.remove(Integer.toString(id));
        }
        edit.apply();
    }
}
