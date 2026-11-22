package com.noamkatzir.tasksapp.widget;

import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.util.AtomicFile;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.ByteArrayOutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

final class WidgetCompletion {
    private static final ExecutorService WORKER = Executors.newSingleThreadExecutor();

    private WidgetCompletion() {}

    static void submit(Context context, long taskId, String version) {
        WORKER.execute(() -> {
            try {
                String requestId = UUID.randomUUID().toString();
                JSONObject operation = new JSONObject()
                        .put("action", "complete_task").put("id", taskId)
                        .put("expected_version", version).put("include_subtasks", false);
                JSONObject command = new JSONObject().put("version", 2)
                        .put("request_id", requestId)
                        .put("operations", new JSONArray().put(operation));
                File directory = new File(WidgetData.directory(context), "widget-requests");
                if (!directory.isDirectory() && !directory.mkdirs()) {
                    throw new java.io.IOException("Cannot create queue");
                }
                File pending = new File(directory, requestId + ".json");
                write(pending, command);
                File settings = new File(WidgetData.directory(context), "sync-settings.json");
                if (!settings.isFile()) {
                    message(context, "Saved. Completion will apply when TasksApp runs.");
                    return;
                }
                JSONObject config;
                try (InputStream input = new java.io.FileInputStream(settings)) {
                    config = new JSONObject(read(input));
                }
                request(config, "/commands", command);
                // A confirmed cloud completion needs no app window. Refresh the widget snapshot.
                JSONObject snapshot = request(config, "/widget", null);
                snapshot.put("theme", WidgetData.snapshot(context).optString("theme", "system"));
                write(new File(WidgetData.directory(context), WidgetData.SNAPSHOT), snapshot);
                pending.delete();
                new Handler(Looper.getMainLooper()).post(() -> TasksWidgetProvider.updateAll(context));
                message(context, "Task completed");
            } catch (Exception error) {
                message(context, "Saved for retry. Open TasksApp sync settings if it needs review.");
            }
        });
    }

    private static JSONObject request(JSONObject config, String path, JSONObject data) throws Exception {
        URL url = new URL(config.getString("url") + path);
        if (!url.getProtocol().equals("https")) {
            throw new java.io.IOException("HTTPS required");
        }
        HttpURLConnection connection = (HttpURLConnection) url.openConnection();
        connection.setInstanceFollowRedirects(false);
        connection.setConnectTimeout(10000);
        connection.setReadTimeout(10000);
        connection.setRequestProperty("Authorization", "Bearer " + config.getString("token"));
        try {
            if (data != null) {
                connection.setRequestMethod("POST");
                connection.setDoOutput(true);
                connection.setRequestProperty("Content-Type", "application/json");
                try (java.io.OutputStream output = connection.getOutputStream()) {
                    output.write(data.toString().getBytes(StandardCharsets.UTF_8));
                }
            }
            if (connection.getResponseCode() != 200) {
                throw new java.io.IOException("Server rejected the request");
            }
            try (InputStream input = connection.getInputStream()) {
                return new JSONObject(read(input));
            }
        } finally {
            connection.disconnect();
        }
    }

    private static String read(InputStream input) throws java.io.IOException {
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        byte[] buffer = new byte[8192];
        int length;
        while ((length = input.read(buffer)) != -1) {
            output.write(buffer, 0, length);
        }
        return new String(output.toByteArray(), StandardCharsets.UTF_8);
    }

    private static void write(File path, JSONObject value) throws java.io.IOException {
        AtomicFile file = new AtomicFile(path);
        FileOutputStream output = file.startWrite();
        try {
            output.write(value.toString().getBytes(StandardCharsets.UTF_8));
            file.finishWrite(output);
        } catch (java.io.IOException error) {
            file.failWrite(output);
            throw error;
        }
    }

    private static void message(Context context, String text) {
        new Handler(Looper.getMainLooper()).post(() ->
                Toast.makeText(context, text, Toast.LENGTH_LONG).show());
    }
}
