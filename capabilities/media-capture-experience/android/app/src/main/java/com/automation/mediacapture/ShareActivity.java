package com.automation.mediacapture;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.text.InputType;
import android.view.ViewGroup;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.Spinner;
import android.widget.TextView;

import org.json.JSONObject;

import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URI;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Explicit Android Shares target. The user must opt in to each remote enqueue. */
public final class ShareActivity extends Activity {
    private static final Pattern LINK = Pattern.compile(
            "https://(?:www\\.)?instagram\\.com/(?:p|reel|tv)/[A-Za-z0-9_-]+/?(?:\\?[^\\s]*)?");
    private EditText endpoint, token, mediaUrl;
    private Spinner mode, quality;
    private TextView status;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        SharedPreferences prefs = getSharedPreferences("local_pairing", MODE_PRIVATE);
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        int spacing = (int)(16 * getResources().getDisplayMetrics().density);
        layout.setPadding(spacing, spacing, spacing, spacing);
        TextView heading = new TextView(this);
        heading.setText("Automation Media Capture — Android Share");
        heading.setTextSize(20);
        layout.addView(heading);

        endpoint = edit(layout, "HTTPS host endpoint (e.g. https://media.example:8765)");
        endpoint.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        endpoint.setText(prefs.getString("endpoint", ""));
        token = edit(layout, "Pairing token from the host");
        token.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        token.setText(prefs.getString("token", ""));
        mediaUrl = edit(layout, "Shared Instagram link");
        mediaUrl.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        mode = new Spinner(this);
        String[] modes = {"video", "audio", "hybrid", "photos"};
        mode.setAdapter(new ArrayAdapter<>(this, android.R.layout.simple_spinner_dropdown_item, modes));
        layout.addView(mode);
        quality = new Spinner(this);
        quality.setAdapter(new ArrayAdapter<>(this, android.R.layout.simple_spinner_dropdown_item,
                new String[] {"best", "small"}));
        layout.addView(quality);

        Button send = new Button(this);
        send.setText("Queue on paired computer");
        layout.addView(send);
        status = new TextView(this);
        status.setText("Only content you are authorized to save. No download begins until you tap Queue.");
        layout.addView(status);
        setContentView(layout);
        acceptIntent(getIntent());

        send.setOnClickListener(v -> {
            String address = endpoint.getText().toString().trim();
            String secret = token.getText().toString().trim();
            String source = mediaUrl.getText().toString().trim();
            if (!address.startsWith("https://") || secret.length() < 40 ||
                    !LINK.matcher(source).matches()) {
                status.setText("Enter a trusted HTTPS endpoint, pairing token, and Instagram post link.");
                return;
            }
            try {
                URI parsed = URI.create(address);
                if (!"https".equals(parsed.getScheme()) || parsed.getUserInfo() != null ||
                    parsed.getHost() == null || parsed.getFragment() != null ||
                    !parsed.getPath().isEmpty() && !"/".equals(parsed.getPath())) {
                    status.setText("Enter an HTTPS origin only, without a path or credentials.");
                    return;
                }
            } catch (IllegalArgumentException ex) {
                status.setText("Invalid HTTPS endpoint.");
                return;
            }
            prefs.edit().putString("endpoint", address).putString("token", secret).apply();
            status.setText("Sending to the paired computer...");
            String selectedMode = (String) mode.getSelectedItem();
            String selectedQuality = ("audio".equals(selectedMode) || "photos".equals(selectedMode))
                    ? "best" : (String) quality.getSelectedItem();
            new Thread(() -> deliver(address, secret, source, selectedMode,
                    selectedQuality)).start();
        });
    }

    private EditText edit(LinearLayout layout, String hint) {
        EditText field = new EditText(this);
        field.setHint(hint);
        field.setSingleLine(true);
        layout.addView(field, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        return field;
    }

    private void acceptIntent(Intent intent) {
        if (intent == null || mediaUrl == null) return;
        String input = Intent.ACTION_SEND.equals(intent.getAction())
                ? intent.getStringExtra(Intent.EXTRA_TEXT)
                : (Intent.ACTION_VIEW.equals(intent.getAction()) && intent.getData() != null
                    ? intent.getDataString() : null);
        if (input != null) {
            Matcher matcher = LINK.matcher(input);
            if (matcher.find()) mediaUrl.setText(matcher.group());
        }
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        acceptIntent(intent);
    }

    private void deliver(String address, String secret, String source, String chosenMode,
                         String chosenQuality) {
        HttpURLConnection connection = null;
        String message;
        try {
            URL url = new URL(address.replaceAll("/+$", "") + "/enqueue");
            connection = (HttpURLConnection) url.openConnection();
            connection.setConnectTimeout(8000);
            connection.setReadTimeout(12000);
            connection.setRequestMethod("POST");
            connection.setDoOutput(true);
            connection.setRequestProperty("Authorization", "Bearer " + secret);
            connection.setRequestProperty("Content-Type", "application/json");
            byte[] body = new JSONObject().put("url", source)
                    .put("mode", chosenMode).put("quality", chosenQuality)
                    .toString().getBytes(StandardCharsets.UTF_8);
            try (OutputStream stream = connection.getOutputStream()) { stream.write(body); }
            int code = connection.getResponseCode();
            message = code == 202 ? "Queued on host. Check its queue for verified completion."
                                  : "Host rejected request (HTTP " + code + ").";
        } catch (Exception exception) {
            message = "Connection failed. Verify a trusted TLS certificate, host reachability and pairing.";
        } finally {
            if (connection != null) connection.disconnect();
        }
        String result = message;
        runOnUiThread(() -> status.setText(result));
    }
}
