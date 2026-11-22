package com.noamkatzir.tasksapp.widget;

import android.appwidget.AppWidgetManager;
import android.content.Context;
import android.content.Intent;
import android.widget.RemoteViews;
import android.widget.RemoteViewsService;
import android.view.View;

import org.json.JSONArray;
import org.json.JSONObject;

public final class WidgetRowsService extends RemoteViewsService {
    @Override
    public RemoteViewsFactory onGetViewFactory(Intent intent) {
        return new Rows(getApplicationContext(), intent.getIntExtra(
                AppWidgetManager.EXTRA_APPWIDGET_ID, AppWidgetManager.INVALID_APPWIDGET_ID));
    }

    private static final class Rows implements RemoteViewsFactory {
        private final Context context;
        private final int widgetId;
        private JSONArray tasks = new JSONArray();
        private long listId = -1;

        Rows(Context context, int widgetId) {
            this.context = context;
            this.widgetId = widgetId;
        }

        @Override public void onCreate() {}

        @Override public void onDataSetChanged() {
            listId = WidgetData.selection(context, widgetId);
            JSONObject list = WidgetData.selected(WidgetData.lists(context), listId);
            JSONArray data = list == null ? null : list.optJSONArray("tasks");
            tasks = data == null ? new JSONArray() : data;
        }

        @Override public void onDestroy() {}

        @Override public int getCount() { return tasks.length(); }

        @Override public RemoteViews getViewAt(int position) {
            JSONObject task = tasks.optJSONObject(position);
            if (task == null) {
                return null;
            }
            RemoteViews row = new RemoteViews(context.getPackageName(), R.layout.tasks_widget_row);
            row.setTextViewText(R.id.tasks_widget_task, task.optString("title"));
            boolean dark = WidgetData.dark(context);
            row.setTextColor(R.id.tasks_widget_task, dark ? 0xFFF0EDFF : 0xFF24204A);
            row.setTextColor(R.id.tasks_widget_date, dark ? 0xFFC0BAFF : 0xFF665A95);
            row.setInt(R.id.tasks_widget_divider, "setBackgroundColor",
                    dark ? 0xFF3A394D : 0xFFDCD8EE);
            String due = task.isNull("due_date") ? "" : task.optString("due_date");
            String repeat = task.isNull("repeat") ? "" : task.optString("repeat");
            String detail = due.isEmpty() ? repeat : repeat.isEmpty() ? due : due + " · " + repeat;
            row.setTextViewText(R.id.tasks_widget_date, detail);
            row.setViewVisibility(R.id.tasks_widget_date, detail.isEmpty() ? View.GONE : View.VISIBLE);
            row.setOnClickFillInIntent(R.id.tasks_widget_row, new Intent()
                    .putExtra(WidgetData.TASK_ID, task.optLong("id"))
                    .putExtra(WidgetData.LIST_ID, listId));
            row.setViewVisibility(R.id.tasks_widget_complete,
                    task.optBoolean("can_complete", false) ? View.VISIBLE : View.GONE);
            row.setOnClickFillInIntent(R.id.tasks_widget_complete, new Intent()
                    .putExtra(WidgetData.TASK_ID, task.optLong("id"))
                    .putExtra(WidgetData.LIST_ID, listId)
                    .putExtra("complete", true)
                    .putExtra("expected_version", task.optString("version")));
            return row;
        }

        @Override public RemoteViews getLoadingView() { return null; }
        @Override public int getViewTypeCount() { return 1; }
        @Override public boolean hasStableIds() { return true; }

        @Override public long getItemId(int position) {
            JSONObject task = tasks.optJSONObject(position);
            return task == null ? -1 : task.optLong("id", -1);
        }
    }
}
