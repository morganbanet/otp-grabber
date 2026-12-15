package com.otpgrabber.phone;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.regex.Pattern;

/** Settings, the "does this look like a code?" check, and sending a text to the PC. */
final class Forwarder {
    private static final String PREFS = "otpgrabber";
    private static final int MAX_LOG = 8;

    private static final Pattern KEYWORDS = Pattern.compile(
            "(?i)code|verif|\\botp\\b|passcode|\\bpin\\b|log ?in|sign[- ]?in|\\b2fa\\b|two[- ]?(factor|step)"
                    + "|confirm|security|one[- ]?time|authenticat|\\bmfa\\b");
    private static final Pattern CODE = Pattern.compile(
            "(?<![\\w])(?:[A-Z]-)?\\d{4,8}(?![\\w])|(?<![\\w])\\d{3}[ -]\\d{3}(?![\\w])"
                    + "|(?<![\\w])(?=[A-Z0-9]*\\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{5,8}(?![\\w])");

    private Forwarder() {}

    static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    static String url(Context c) {
        return prefs(c).getString("url", "");
    }

    static void setUrl(Context c, String url) {
        prefs(c).edit().putString("url", url.trim()).apply();
    }

    static boolean onlyCodes(Context c) {
        return prefs(c).getBoolean("only_codes", true);
    }

    static void setOnlyCodes(Context c, boolean on) {
        prefs(c).edit().putBoolean("only_codes", on).apply();
    }

    /** True for texts like "Your code is 123456"; chats and adverts are left on the phone. */
    static boolean looksLikeCode(String text) {
        return text != null && KEYWORDS.matcher(text).find() && CODE.matcher(text).find();
    }

    static boolean validUrl(String url) {
        return url != null && url.matches("(?i)https?://[^\\s/]+(:\\d+)?/sms\\?key=\\S+");
    }

    /**
     * Sends one text to the PC. Blocking. Returns null on success, otherwise what went wrong.
     * The PC answers with the code it found, which is then copied/shown on this phone too.
     */
    static String send(Context c, String url, String from, String text, String source) {
        HttpURLConnection conn = null;
        try {
            JSONObject body = new JSONObject();
            body.put("from", from == null ? "" : from);
            body.put("text", text == null ? "" : text);
            body.put("source", source);
            body.put("device", android.os.Build.MODEL);
            byte[] bytes = body.toString().getBytes(StandardCharsets.UTF_8);

            conn = (HttpURLConnection) new URL(url).openConnection();
            conn.setConnectTimeout(3000);
            conn.setReadTimeout(3000);
            conn.setRequestMethod("POST");
            conn.setDoOutput(true);
            conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            conn.setFixedLengthStreamingMode(bytes.length);
            try (OutputStream out = conn.getOutputStream()) {
                out.write(bytes);
            }
            int status = conn.getResponseCode();
            if (status == 200) {
                try {
                    String code = new JSONObject(readAll(conn.getInputStream())).optString("code", "");
                    if (!code.isEmpty() && !"null".equals(code)) {
                        String kind = "whatsapp".equals(source) ? "WhatsApp" : "test".equals(source) ? "Test" : "Text message";
                        Codes.deliver(c, code, from == null || from.isEmpty() ? kind : from, kind, source, null);
                    }
                } catch (JSONException | IOException ignored) {
                    // the text still reached the PC
                }
                return null;
            }
            if (status == 403) return "the PC didn't accept the key. Pair again.";
            return "the PC answered " + status;
        } catch (JSONException e) {
            return "couldn't prepare the message";
        } catch (IOException e) {
            return "couldn't reach the PC. Is it on the same Wi-Fi with OTP Grabber open?";
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    static String readAll(java.io.InputStream in) throws IOException {
        try (java.io.InputStream stream = in) {
            java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
            byte[] buf = new byte[4096];
            for (int n; (n = stream.read(buf)) > 0; ) out.write(buf, 0, n);
            return out.toString("UTF-8");
        }
    }

    static void log(Context c, String line) {
        String stamp = new SimpleDateFormat("HH:mm", Locale.getDefault()).format(new Date());
        String old = prefs(c).getString("log", "");
        StringBuilder out = new StringBuilder(stamp + "  " + line);
        String[] lines = old.isEmpty() ? new String[0] : old.split("\n");
        for (int i = 0; i < lines.length && i < MAX_LOG - 1; i++) out.append('\n').append(lines[i]);
        prefs(c).edit().putString("log", out.toString()).apply();
    }

    static String[] recent(Context c) {
        String log = prefs(c).getString("log", "");
        return log.isEmpty() ? new String[0] : log.split("\n");
    }
}
