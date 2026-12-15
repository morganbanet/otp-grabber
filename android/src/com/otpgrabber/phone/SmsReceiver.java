package com.otpgrabber.phone;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.SystemClock;
import android.provider.Telephony;
import android.telephony.SmsMessage;

/** Runs whenever a text arrives (even with the app closed) and passes codes on to the PC. */
public class SmsReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        if (!Telephony.Sms.Intents.SMS_RECEIVED_ACTION.equals(intent.getAction())) return;
        SmsMessage[] parts = Telephony.Sms.Intents.getMessagesFromIntent(intent);
        if (parts == null || parts.length == 0 || parts[0] == null) return;

        // A long text arrives in several parts; join them back together.
        final String from = parts[0].getDisplayOriginatingAddress();
        StringBuilder body = new StringBuilder();
        for (SmsMessage part : parts) {
            if (part != null && part.getMessageBody() != null) body.append(part.getMessageBody());
        }
        final String text = body.toString();
        final Context app = context.getApplicationContext();
        // Handle the code on this phone straight away (works without the PC)...
        String code = Extract.findCode(text);
        if (code != null) Codes.deliver(app, code, from, "Text message", "sms", null);
        // ...and pass the text on to the PC too, if paired.
        final String url = Forwarder.url(app);
        if (url.isEmpty()) {
            if (code != null) Forwarder.log(app, "Code from text by " + from);
            return;
        }
        if (Forwarder.onlyCodes(app) && !Forwarder.looksLikeCode(text)) return;

        final PendingResult pending = goAsync();
        new Thread(() -> {
            try {
                long started = SystemClock.elapsedRealtime();
                String error = Forwarder.send(app, url, from, text, "sms");
                if (error != null && SystemClock.elapsedRealtime() - started < 3000) {
                    SystemClock.sleep(1500);  // Wi-Fi may still be waking up; try once more
                    error = Forwarder.send(app, url, from, text, "sms");
                }
                Forwarder.log(app, error == null ? "Sent text from " + from : "Couldn't send text from " + from
                        + ": " + error);
            } finally {
                pending.finish();
            }
        }).start();
    }
}
