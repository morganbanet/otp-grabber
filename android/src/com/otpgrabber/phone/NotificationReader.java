package com.otpgrabber.phone;

import android.app.Notification;
import android.content.ComponentName;
import android.content.Context;
import android.os.Build;
import android.os.Bundle;
import android.os.Parcelable;
import android.os.SystemClock;
import android.service.notification.NotificationListenerService;
import android.service.notification.StatusBarNotification;
import android.util.Log;

import java.util.Arrays;
import java.util.HashSet;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;

/**
 * Reads WhatsApp notifications (with the notification access you grant in Android settings) and
 * passes on messages that look like verification codes. Notifications from every other app are
 * ignored, and WhatsApp chats that don't look like codes never leave the phone.
 */
public class NotificationReader extends NotificationListenerService {
    static final String TAG = "OTPGrabber";
    /** Set by build_apk.py --test so shell-posted notifications can stand in for WhatsApp. */
    static final boolean TEST_BUILD = false;
    static final Set<String> WATCHED = new HashSet<>(TEST_BUILD
            ? Arrays.asList("com.whatsapp", "com.whatsapp.w4b", "com.android.shell")
            : Arrays.asList("com.whatsapp", "com.whatsapp.w4b"));

    /** WhatsApp re-posts the same notification as more messages arrive; remember what we've sent. */
    private static final Map<String, Long> recent = new LinkedHashMap<>();

    static boolean enabled(Context c) {
        ComponentName me = new ComponentName(c, NotificationReader.class);
        if (Build.VERSION.SDK_INT >= 27) {
            android.app.NotificationManager nm = c.getSystemService(android.app.NotificationManager.class);
            return nm != null && nm.isNotificationListenerAccessGranted(me);
        }
        String list = android.provider.Settings.Secure.getString(c.getContentResolver(),
                "enabled_notification_listeners");
        return list != null && list.contains(me.flattenToString());
    }

    /** The command that lets this app see codes in notifications on Android 15+ (run from a PC with adb). */
    static final String ALLOW_COMMAND =
            "adb shell cmd appops set com.otpgrabber.phone RECEIVE_SENSITIVE_NOTIFICATIONS allow";

    /**
     * False on Android 15+ when Android hides codes in notifications from this app ("Sensitive notification
     * content hidden"): WhatsApp codes can't be read until it's allowed with ALLOW_COMMAND.
     */
    static boolean canSeeCodes(Context c) {
        if (Build.VERSION.SDK_INT < 35) return true;
        if (c.checkSelfPermission("android.permission.RECEIVE_SENSITIVE_NOTIFICATIONS")
                == android.content.pm.PackageManager.PERMISSION_GRANTED) return true;
        try {
            android.app.AppOpsManager ops = c.getSystemService(android.app.AppOpsManager.class);
            return ops.unsafeCheckOpNoThrow("android:receive_sensitive_notifications",
                    android.os.Process.myUid(), c.getPackageName()) == android.app.AppOpsManager.MODE_ALLOWED;
        } catch (RuntimeException unknownOp) {
            return true;  // this Android version doesn't have the protection
        }
    }

    /**
     * An installed WhatsApp (or WhatsApp Business) that isn't allowed to show notifications, or null.
     * Its codes then never reach this app: there's no notification to read.
     */
    static String whatsappWithNotificationsOff(Context c) {
        if (Build.VERSION.SDK_INT < 33) return null;  // older Android: notifications are on unless blocked by hand
        android.content.pm.PackageManager pm = c.getPackageManager();
        for (String pkg : new String[]{"com.whatsapp", "com.whatsapp.w4b"}) {
            try {
                pm.getPackageInfo(pkg, 0);
            } catch (android.content.pm.PackageManager.NameNotFoundException notInstalled) {
                continue;
            }
            if (pm.checkPermission("android.permission.POST_NOTIFICATIONS", pkg)
                    != android.content.pm.PackageManager.PERMISSION_GRANTED) return pkg;
        }
        return null;
    }

    /** Android's stand-in text when it hides a notification's content from this app. */
    static boolean looksHidden(String text) {
        return text != null && text.toLowerCase(java.util.Locale.ROOT).contains("sensitive notification content");
    }

    @Override
    public void onNotificationPosted(StatusBarNotification sbn) {
        if (sbn == null || !WATCHED.contains(sbn.getPackageName())) return;
        Notification n = sbn.getNotification();
        if (n == null || (n.flags & Notification.FLAG_GROUP_SUMMARY) != 0) return;

        Bundle extras = n.extras;
        String[] newest = newestMessage(extras);
        String from = newest[0], text = newest[1];
        if (TEST_BUILD) Log.i(TAG, "notification from " + sbn.getPackageName() + ": [" + from + "] " + text);
        if (looksHidden(text)) {
            if (remember("hidden\n" + from)) {
                Forwarder.log(getApplicationContext(), "Android hid a WhatsApp code from " + (from.isEmpty() ? "a chat"
                        : from) + " (see step 4)");
            }
            return;
        }
        if (text == null || text.isEmpty() || !Forwarder.looksLikeCode(text)) return;
        if (!remember(from + "\n" + text)) return;

        final Context app = getApplicationContext();
        final String sender = from == null || from.isEmpty() ? "WhatsApp" : from;
        String code = Extract.findCode(text);
        if (code != null) Codes.deliver(app, code, sender, "WhatsApp", "whatsapp", null);  // works without the PC
        final String url = Forwarder.url(app);
        if (url.isEmpty()) {
            if (code != null) Forwarder.log(app, "WhatsApp code from " + sender);
            return;
        }
        new Thread(() -> {
            String error = Forwarder.send(app, url, sender, text, "whatsapp");
            if (error != null) {
                SystemClock.sleep(1500);  // Wi-Fi may still be waking up; try once more
                error = Forwarder.send(app, url, sender, text, "whatsapp");
            }
            Forwarder.log(app, error == null ? "Sent WhatsApp code from " + sender
                    : "Couldn't send WhatsApp code from " + sender + ": " + error);
        }).start();
    }

    /** {sender, text} of the newest message in a WhatsApp-style (MessagingStyle) notification. */
    static String[] newestMessage(Bundle extras) {
        String title = str(extras.getCharSequence(Notification.EXTRA_CONVERSATION_TITLE));
        if (title.isEmpty()) title = str(extras.getCharSequence(Notification.EXTRA_TITLE));
        Parcelable[] messages = extras.getParcelableArray(Notification.EXTRA_MESSAGES);
        if (messages != null && messages.length > 0 && messages[messages.length - 1] instanceof Bundle) {
            Bundle last = (Bundle) messages[messages.length - 1];
            String text = str(last.getCharSequence("text"));
            String sender = str(last.getCharSequence("sender"));
            if (sender.isEmpty() && Build.VERSION.SDK_INT >= 28) {
                Object person = last.get("sender_person");
                if (person instanceof android.app.Person) sender = str(((android.app.Person) person).getName());
            }
            if (!text.isEmpty()) return new String[]{sender.isEmpty() ? title : sender, text};
        }
        String text = str(extras.getCharSequence(Notification.EXTRA_BIG_TEXT));
        if (text.isEmpty()) text = str(extras.getCharSequence(Notification.EXTRA_TEXT));
        return new String[]{title, text};
    }

    private static synchronized boolean remember(String key) {
        long now = SystemClock.elapsedRealtime();
        for (Iterator<Map.Entry<String, Long>> it = recent.entrySet().iterator(); it.hasNext(); ) {
            if (now - it.next().getValue() > 10 * 60 * 1000) it.remove();
        }
        if (recent.containsKey(key)) return false;
        recent.put(key, now);
        return true;
    }

    private static String str(CharSequence cs) {
        return cs == null ? "" : cs.toString().trim();
    }
}
