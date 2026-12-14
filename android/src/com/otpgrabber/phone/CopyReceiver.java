package com.otpgrabber.phone;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.widget.Toast;

/** The "Copy" button (and tap) on a code notification. */
public class CopyReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        String code = intent.getStringExtra("code");
        if (code == null) return;
        if (Codes.copyToClipboard(context, code) && android.os.Build.VERSION.SDK_INT < 33) {
            // Android 13+ shows its own "copied" confirmation
            Toast.makeText(context, "Copied " + code, Toast.LENGTH_SHORT).show();
        }
    }
}
