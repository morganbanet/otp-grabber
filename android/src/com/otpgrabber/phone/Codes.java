package com.otpgrabber.phone;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.media.AudioAttributes;
import android.media.MediaPlayer;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;


/** What happens on the phone when a code turns up: copy it, show it, play the sound. */
final class Codes {
    static final String CHANNEL_CODES = "codes_v1";
    static final String CHANNEL_LINK = "link_v1";
    static final String ACTION_NEW_CODE = "com.otpgrabber.phone.NEW_CODE";

    private static final Handler MAIN = new Handler(Looper.getMainLooper());

    private Codes() {}

    // ---- settings (same as the PC app's, where they make sense on a phone) ----

    static boolean copy(Context c) { return Forwarder.prefs(c).getBoolean("copy", true); }
    static boolean popup(Context c) { return Forwarder.prefs(c).getBoolean("popup", true); }
    static int popupSeconds(Context c) { return Forwarder.prefs(c).getInt("popup_seconds", 30); }
    static boolean sound(Context c) { return Forwarder.prefs(c).getBoolean("sound", true); }
    static int volume(Context c) { return Forwarder.prefs(c).getInt("volume", 100); }
    static boolean emailCodes(Context c) { return Forwarder.prefs(c).getBoolean("email_codes", true); }

    /** A code arrived (from this phone's texts, WhatsApp, or the PC's email). Safe from any thread. */
    static void deliver(Context context, String code, String from, String detail) {
        final Context c = context.getApplicationContext();
        if (code == null || code.isEmpty() || !firstTime(c, code)) return;
        Forwarder.prefs(c).edit().putString("last_code", code).putString("last_from", from)
                .putString("last_detail", detail).putLong("last_time", System.currentTimeMillis()).apply();
        MAIN.post(() -> {
            boolean copied = copy(c) && copyToClipboard(c, code);
            android.util.Log.i("OTPGrabber", "new code from " + detail + ": copied=" + copied + " popup=" + popup(c)
                    + " sound=" + sound(c));
            if (popup(c)) showNotification(c, code, from, detail, copied);
            if (sound(c)) playSound(c);
            c.sendBroadcast(new Intent(ACTION_NEW_CODE).setPackage(c.getPackageName()));
        });
    }

    /**
     * The same code often arrives more than once (a text, then the PC repeating it, or the inbox being
     * re-checked after the app restarts); handle it once. Saved, so restarts and updates don't repeat a code.
     */
    private static synchronized boolean firstTime(Context c, String code) {
        long now = System.currentTimeMillis();
        StringBuilder keep = new StringBuilder();
        boolean seenBefore = false;
        for (String entry : Forwarder.prefs(c).getString("recent_codes", "").split(",")) {
            int colon = entry.lastIndexOf(':');
            if (colon <= 0) continue;
            long when;
            try {
                when = Long.parseLong(entry.substring(colon + 1));
            } catch (NumberFormatException e) {
                continue;
            }
            if (now - when > 10 * 60 * 1000 || when > now) continue;  // forget after 10 minutes
            if (entry.substring(0, colon).equals(code)) seenBefore = true;
            keep.append(entry).append(',');
        }
        if (!seenBefore) keep.append(code).append(':').append(now);
        Forwarder.prefs(c).edit().putString("recent_codes", keep.toString()).commit();
        return !seenBefore;
    }

    static boolean copyToClipboard(Context c, String code) {
        try {
            ClipboardManager cm = (ClipboardManager) c.getSystemService(Context.CLIPBOARD_SERVICE);
            // Deliberately not marked "sensitive": keyboards like Gboard hide sensitive clips from their
            // paste suggestion, which is the quickest way to use the code. Codes expire within minutes anyway.
            cm.setPrimaryClip(ClipData.newPlainText("Verification code", code));
            return true;
        } catch (RuntimeException e) {
            android.util.Log.w("OTPGrabber", "couldn't copy to the clipboard", e);
            return false;
        }
    }

    static String group(String code) {
        if (code.matches("\\d{6}|\\d{8}")) return code.substring(0, code.length() / 2) + " " + code.substring(code.length() / 2);
        return code;
    }

    // ---- notifications ----

    static void ensureChannels(Context c) {
        if (Build.VERSION.SDK_INT < 26) return;
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        NotificationChannel codes = new NotificationChannel(CHANNEL_CODES, "Verification codes",
                NotificationManager.IMPORTANCE_HIGH);
        codes.setDescription("Pops up when a code arrives");
        codes.setSound(null, null);  // the app plays its own sound, at its own volume
        codes.enableVibration(true);
        nm.createNotificationChannel(codes);
        NotificationChannel link = new NotificationChannel(CHANNEL_LINK, "Watching for codes",
                NotificationManager.IMPORTANCE_MIN);
        link.setDescription("Android needs this shown while the app watches your email and links to your PC");
        link.setShowBadge(false);
        nm.createNotificationChannel(link);
    }

    @SuppressWarnings("deprecation")
    static Notification.Builder builder(Context c, String channel) {
        return Build.VERSION.SDK_INT >= 26 ? new Notification.Builder(c, channel) : new Notification.Builder(c);
    }

    @SuppressWarnings("deprecation")
    private static void showNotification(Context c, String code, String from, String detail, boolean copied) {
        ensureChannels(c);
        Intent copyIntent = new Intent(c, CopyReceiver.class).putExtra("code", code);
        int id = 1000 + (code.hashCode() & 0xffff);
        PendingIntent copy = PendingIntent.getBroadcast(c, id, copyIntent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        String sub = from + (detail == null || detail.isEmpty() || detail.equals(from) ? "" : "  ·  " + detail);
        Notification.Builder b = builder(c, CHANNEL_CODES)
                .setSmallIcon(R.mipmap.ic_launcher_foreground)
                .setColor(Themes.current(c).accent)
                .setContentTitle(group(code))
                .setContentText((copied ? "Copied  ·  " : "") + sub)
                .setContentIntent(copy)
                .setAutoCancel(true)
                .setCategory(Notification.CATEGORY_MESSAGE)
                .setVisibility(Notification.VISIBILITY_PRIVATE)
                .setPriority(Notification.PRIORITY_HIGH)
                .addAction(new Notification.Action.Builder(null, "Copy", copy).build());
        if (Build.VERSION.SDK_INT >= 26) b.setTimeoutAfter(popupSeconds(c) * 1000L);
        try {
            c.getSystemService(NotificationManager.class).notify(id, b.build());
        } catch (SecurityException ignored) {
            // notifications not allowed; the clipboard and sound still work
        }
    }

    /** "Preview" in settings: the popup and sound, without touching the clipboard. */
    static void preview(Context c) {
        int s = popupSeconds(c);
        if (popup(c)) showNotification(c, "123456", "Preview", "stays for " + s + " second" + (s == 1 ? "" : "s"), false);
        if (sound(c)) playSound(c);
    }

    // ---- sound ----

    static void playSound(Context c) {
        int volume = volume(c);
        if (volume <= 0) return;
        try {
            AudioAttributes attrs = new AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_NOTIFICATION_EVENT)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                    .build();
            MediaPlayer player = MediaPlayer.create(c, R.raw.notification, attrs,
                    ((android.media.AudioManager) c.getSystemService(Context.AUDIO_SERVICE)).generateAudioSessionId());
            if (player == null) return;
            float v = volume / 100f;
            player.setVolume(v, v);
            player.setOnCompletionListener(MediaPlayer::release);
            player.start();
        } catch (RuntimeException ignored) {
            // no sound is better than a crash
        }
    }

    static SharedPreferences.Editor edit(Context c) {
        return Forwarder.prefs(c).edit();
    }
}
