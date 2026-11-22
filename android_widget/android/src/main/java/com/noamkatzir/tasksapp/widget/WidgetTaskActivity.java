package com.noamkatzir.tasksapp.widget;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;

import java.util.UUID;

public final class WidgetTaskActivity extends Activity {
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        long taskId = getIntent().getLongExtra(WidgetData.TASK_ID, -1);
        long listId = getIntent().getLongExtra(WidgetData.LIST_ID, -1);
        if (getIntent().getBooleanExtra("complete", false) && taskId > 0) {
            WidgetCompletion.submit(getApplicationContext(), taskId,
                    getIntent().getStringExtra("expected_version"));
            finish();
            return;
        }
        Intent launcher = getPackageManager().getLaunchIntentForPackage(getPackageName());
        if (launcher != null && launcher.getComponent() != null && taskId > 0 && listId > 0) {
            Uri route = Uri.parse("tasksapp://widget/widget/list/" + listId + "/task/" + taskId
                    + "?tap=" + UUID.randomUUID());
            Intent open = new Intent(Intent.ACTION_VIEW, route)
                    .setComponent(launcher.getComponent())
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP
                            | Intent.FLAG_ACTIVITY_SINGLE_TOP);
            startActivity(open);
        }
        finish();
    }
}
