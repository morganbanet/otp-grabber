package com.otpgrabber.phone;

import android.app.Notification;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;
import android.os.PowerManager;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONObject;

import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Runs in the background while there's anything to watch:
 *  - each linked inbox, watched straight from the phone (works with the PC off), and
 *  - optionally, a link to the PC app so codes it finds also arrive here.
 * Android requires a visible notification while this runs.
 */
public class CodeService extends Service {
    static final String ACTION_STATUS = "com.otpgrabber.phone.STATUS";
    private static final int LINK_ID = 1;
    private static final String TAG = "OTPGrabber";

    private final Map<String, ImapWatcher> watchers = new HashMap<>();
    private final Map<String, String> watcherConfig = new HashMap<>();  // email -> settings it started with
    private volatile boolean pcRunning;
    private volatile HttpURLConnection pcConnection;
    private Thread pcThread;
    private volatile String pcStatus = null;
    private String shownStatus = "";

    static boolean wanted(Context c) {
        return !Accounts.list(c).isEmpty() || (Codes.emailCodes(c) && !Forwarder.url(c).isEmpty());
    }

    /** Start, update or stop the service to match the settings. */
    static void sync(Context c) {
        Intent i = new Intent(c, CodeService.class);
        try {
            if (!wanted(c)) {
                c.stopService(i);
            } else if (Build.VERSION.SDK_INT >= 26) {
                c.startForegroundService(i);
            } else {
                c.startService(i);
            }
        } catch (RuntimeException e) {
            Log.w(TAG, "couldn't start watching", e);
        }
    }

    @Override
    public void onCreate() {
        super.onCreate();
        Codes.ensureChannels(this);
        Notification n = notification("Starting…");
        if (Build.VERSION.SDK_INT >= 34) {
            startForeground(LINK_ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        } else {
            startForeground(LINK_ID, n);
        }
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (!wanted(this)) {
            stopSelf();
            return START_NOT_STICKY;
        }
        reconcile();
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        for (ImapWatcher w : watchers.values()) w.stop();
        watchers.clear();
        stopPc();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    /** Start/stop watchers and the PC link so they match the saved settings. */
    private synchronized void reconcile() {
        List<Accounts.Account> accounts = Accounts.list(this);
        Set<String> keep = new HashSet<>();
        for (Accounts.Account a : accounts) {
            String password = Accounts.password(this, a.email);
            String config = a.host + "|" + a.port + "|" + a.folder + "|" + (password == null ? "" : password.hashCode());
            keep.add(a.email);
            if (config.equals(watcherConfig.get(a.email)) && watchers.containsKey(a.email)) continue;
            ImapWatcher old = watchers.remove(a.email);
            if (old != null) old.stop();
            watcherConfig.put(a.email, config);
            if (password == null) {
                setStatus(a.email, "error", "No saved password. Tap Edit to add it.");
                continue;
            }
            ImapWatcher w = new ImapWatcher(a.email, a.host, a.port, a.folder, password, listener);
            watchers.put(a.email, w);
            new Thread(w, "imap-" + a.email).start();
        }
        for (String email : new HashSet<>(watchers.keySet())) {
            if (!keep.contains(email)) {
                watchers.remove(email).stop();
                watcherConfig.remove(email);
                Accounts.STATUS.remove(email);
            }
        }
        if (Codes.emailCodes(this) && !Forwarder.url(this).isEmpty()) startPc();
        else stopPc();
        updateNotification();
    }

    private final ImapWatcher.Listener listener = new ImapWatcher.Listener() {
        @Override
        public void onCode(String account, String code, String sender, String subject, String messageKey) {
            PowerManager.WakeLock lock = ((PowerManager) getSystemService(POWER_SERVICE))
                    .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "otpgrabber:email");
            lock.acquire(10_000);
            Codes.deliver(CodeService.this, code, sender, account, "imap:" + account, messageKey);
        }

        @Override
        public void onStatus(String account, String kind, String message) {
            Log.i(TAG, "inbox " + kind + ": " + message);
            setStatus(account, kind, message);
        }
    };

    private void setStatus(String email, String kind, String message) {
        Accounts.STATUS.put(email, new String[]{kind, message});
        sendBroadcast(new Intent(ACTION_STATUS).setPackage(getPackageName()));
        updateNotification();
    }

    // ---------------------------------------------------------------- the PC link

    private void startPc() {
        if (pcThread != null && pcThread.isAlive()) return;
        pcRunning = true;
        pcThread = new Thread(this::pcLoop, "otp-pc-link");
        pcThread.start();
    }

    private void stopPc() {
        pcRunning = false;
        HttpURLConnection c = pcConnection;
        if (c != null) c.disconnect();
        if (pcThread != null) pcThread.interrupt();
        pcThread = null;
        pcStatus = null;
    }

    private void pcLoop() {
        // Remembered across restarts, so a code found while the app was restarting still arrives
        // (the PC keeps codes for 5 minutes).
        long since = Forwarder.prefs(this).getLong("events_since", 0);
        int backoff = 2;
        PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
        while (pcRunning) {
            String base = Forwarder.url(this);
            if (base.isEmpty()) break;
            HttpURLConnection conn = null;
            try {
                String url = base.replace("/sms?", "/events?") + "&since=" + since
                        + "&device=" + URLEncoder.encode(Build.MODEL, "UTF-8");
                conn = (HttpURLConnection) new URL(url).openConnection();
                pcConnection = conn;
                conn.setConnectTimeout(5000);
                conn.setReadTimeout(40000);  // the PC answers within 25 s even when nothing happens
                int status = conn.getResponseCode();
                if (status == 403) {
                    pcStatus("Your PC no longer accepts this phone. Pair again.");
                    sleep(60);
                    continue;
                }
                if (status != 200) throw new java.io.IOException("status " + status);
                JSONObject body = new JSONObject(Forwarder.readAll(conn.getInputStream()));
                PowerManager.WakeLock lock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "otpgrabber:code");
                lock.acquire(10_000);
                try {
                    JSONArray events = body.optJSONArray("events");
                    if (events != null && events.length() > 0) Log.i(TAG, "got " + events.length() + " code(s) from the PC");
                    for (int i = 0; events != null && i < events.length(); i++) {
                        JSONObject e = events.getJSONObject(i);
                        String account = e.optString("account", "");
                        String detail = account.isEmpty() ? e.optString("detail", "") : account;
                        Codes.deliver(this, e.optString("code"), e.optString("from", "Your PC"), detail,
                                "pc:" + detail, "pc:" + e.optLong("id"));
                    }
                } finally {
                    if (lock.isHeld()) lock.release();
                }
                long last = body.optLong("last", since);
                if (last != since) Forwarder.prefs(this).edit().putLong("events_since", last).apply();
                since = last;
                backoff = 2;
                pcStatus("connected to your PC");
            } catch (Exception e) {
                if (!pcRunning) break;
                Log.i(TAG, "connection to the PC failed: " + e);
                pcStatus("PC not reachable");
                sleep(backoff);
                backoff = Math.min(backoff * 2, 60);
            } finally {
                if (conn != null) conn.disconnect();
                pcConnection = null;
            }
        }
    }

    private void pcStatus(String s) {
        if (s.equals(pcStatus)) return;
        pcStatus = s;
        Log.i(TAG, "pc: " + s);
        updateNotification();
    }

    private void sleep(int seconds) {
        long end = System.currentTimeMillis() + seconds * 1000L;
        while (pcRunning && System.currentTimeMillis() < end) {
            try {
                Thread.sleep(500);
            } catch (InterruptedException e) {
                return;
            }
        }
    }

    // ---------------------------------------------------------------- the permanent notification

    private synchronized void updateNotification() {
        int total = watchers.size(), watching = 0, problems = 0;
        for (String email : watchers.keySet()) {
            String[] s = Accounts.STATUS.get(email);
            if (s == null) continue;
            if (s[0].equals("watching")) watching++;
            if (s[0].equals("error")) problems++;
        }
        for (Accounts.Account a : Accounts.list(this)) {
            String[] s = Accounts.STATUS.get(a.email);
            if (!watchers.containsKey(a.email) && s != null && s[0].equals("error")) problems++;
        }
        StringBuilder text = new StringBuilder();
        if (problems > 0) {
            text.append(problems == 1 ? "1 inbox needs attention" : problems + " inboxes need attention");
        } else if (total > 0) {
            text.append(watching == total ? "Watching " + (total == 1 ? "your inbox" : total + " inboxes")
                    : "Connecting to your email…");
        }
        if (pcStatus != null) text.append(text.length() > 0 ? "  ·  " : "").append(capitalizeIfFirst(text, pcStatus));
        String s = text.length() == 0 ? "Ready" : text.toString();
        if (s.equals(shownStatus)) return;
        shownStatus = s;
        try {
            getSystemService(NotificationManager.class).notify(LINK_ID, notification(s));
        } catch (SecurityException ignored) {
            // notifications not allowed; watching still works
        }
    }

    private static String capitalizeIfFirst(StringBuilder soFar, String s) {
        return soFar.length() == 0 && !s.isEmpty() ? Character.toUpperCase(s.charAt(0)) + s.substring(1) : s;
    }

    private Notification notification(String text) {
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class),
                PendingIntent.FLAG_IMMUTABLE);
        return Codes.builder(this, Codes.CHANNEL_LINK)
                .setSmallIcon(R.mipmap.ic_launcher_foreground)
                .setContentTitle("OTP Grabber")
                .setContentText(text)
                .setContentIntent(open)
                .setOngoing(true)
                .setShowWhen(false)
                .build();
    }
}
