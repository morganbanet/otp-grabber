package com.otpgrabber.phone;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.provider.Settings;
import android.text.InputType;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.IntentFilter;
import android.content.res.ColorStateList;
import android.widget.Button;
import android.widget.SeekBar;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;
import android.widget.Toast;

/** One screen: allow texts, pair with the PC, keep running in the background, and a test button. */
public class MainActivity extends Activity {
    // Set from the chosen theme in onCreate (see Themes), before the screen is built.
    private static int BG, CARD, BORDER, FG, MUTED, HINT, ACCENT, AMBER, RED, BUTTON, TRACK, KNOB, KNOB_OFF;
    private static final int SMS_REQUEST = 1;
    private static final int NOTIFY_REQUEST = 2;

    private final Handler main = new Handler(Looper.getMainLooper());
    private TextView statusLine, statusDetail, smsState, batteryState, whatsappState, logView;
    private Button smsButton, batteryButton, whatsappButton, testButton;
    private LinearLayout smsHelp, latestCard;
    private TextView latestCode, latestMeta;
    private View popupControls, soundControls;
    private LinearLayout notifyWarning, accountsBox, whatsappHidden, whatsappOff;
    private final BroadcastReceiver newCode = new BroadcastReceiver() {
        @Override
        public void onReceive(Context c, Intent i) {
            showLatest();
            refresh();
        }
    };
    private EditText urlField;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        Themes.Palette palette = Themes.current(this);
        applyTheme(palette);
        getWindow().setStatusBarColor(BG);
        getWindow().setNavigationBarColor(BG);
        // Android 15 draws apps edge to edge and ignores the bar colours: the window background shows instead.
        getWindow().setBackgroundDrawable(new android.graphics.drawable.ColorDrawable(BG));
        setContentView(build());
        lightSystemBars(palette.light);
        handlePairing(getIntent());
        askForNotifications(false);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handlePairing(intent);
    }

    @Override
    protected void onResume() {
        super.onResume();
        IntentFilter filter = new IntentFilter(Codes.ACTION_NEW_CODE);
        filter.addAction(CodeService.ACTION_STATUS);
        if (Build.VERSION.SDK_INT >= 33) {
            registerReceiver(newCode, filter, Context.RECEIVER_NOT_EXPORTED);
        } else {
            registerReceiver(newCode, filter);
        }
        refresh();
        showLatest();
        CodeService.sync(this);
    }

    @Override
    protected void onPause() {
        super.onPause();
        unregisterReceiver(newCode);
    }

    /** Android 13+ needs permission for the code popups (and to show the connection notification). */
    private boolean canNotify() {
        return Build.VERSION.SDK_INT < 33
                || checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED;
    }

    private void askForNotifications(boolean force) {
        if (canNotify()) return;
        if (!force && !(Codes.popup(this) || Codes.emailCodes(this))) return;
        boolean blocked = Forwarder.prefs(this).getBoolean("asked_notify", false)
                && !shouldShowRequestPermissionRationale(Manifest.permission.POST_NOTIFICATIONS);
        if (blocked) {
            if (!force) return;
            // Android stopped asking after "Don't allow"; the switch lives in the app's notification settings.
            Intent i = new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS);
            i.putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName());
            startActivity(i);
            return;
        }
        Forwarder.prefs(this).edit().putBoolean("asked_notify", true).apply();
        requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, NOTIFY_REQUEST);
    }

    private void showLatest() {
        android.content.SharedPreferences p = Forwarder.prefs(this);
        String code = p.getString("last_code", "");
        long when = p.getLong("last_time", 0);
        boolean show = !code.isEmpty() && System.currentTimeMillis() - when < 24 * 3600 * 1000L;
        latestCard.setVisibility(show ? View.VISIBLE : View.GONE);
        if (!show) return;
        boolean fresh = System.currentTimeMillis() - when < 10 * 60 * 1000L;
        latestCode.setText(Codes.group(code));
        latestCode.setTextColor(fresh ? FG : MUTED);
        String detail = p.getString("last_detail", "");
        String from = p.getString("last_from", "");
        String ago = android.text.format.DateUtils.getRelativeTimeSpanString(when, System.currentTimeMillis(),
                android.text.format.DateUtils.MINUTE_IN_MILLIS).toString();
        latestMeta.setText(from + (detail.isEmpty() || detail.equals(from) ? "" : "  \u00b7  " + detail)
                + "\n" + ago + (fresh ? "" : "  \u00b7  probably expired"));
    }

    // ---------------------------------------------------------------- pairing

    /** otpgrabber://pair?url=http://192.168.1.20:8765/sms?key=... from the page the PC's QR code opens. */
    private void handlePairing(Intent intent) {
        Uri data = intent == null ? null : intent.getData();
        if (data == null || !"otpgrabber".equals(data.getScheme())) return;
        String url = data.getQueryParameter("url");
        if (!Forwarder.validUrl(url)) {
            toast("That pairing link didn't look right. Scan the QR code on your PC again.");
            return;
        }
        Forwarder.setUrl(this, url);
        urlField.setText(url);
        refresh();
        sendTest(true);
    }

    private void saveTypedUrl() {
        String url = urlField.getText().toString().trim();
        if (!Forwarder.validUrl(url)) {
            toast("Copy the whole address shown on your PC, starting with http://");
            return;
        }
        Forwarder.setUrl(this, url);
        refresh();
        sendTest(true);
    }

    private void sendTest(boolean pairing) {
        final String url = Forwarder.url(this);
        if (url.isEmpty()) {
            toast("Pair with your PC first.");
            return;
        }
        testButton.setEnabled(false);
        statusDetail.setText(pairing ? "Checking the connection\u2026" : "Sending a test code\u2026");
        new Thread(() -> {
            String error = Forwarder.send(this, url, pairing ? "Phone paired" : "Test from your phone",
                    "Your OTP Grabber test code is 246810", "test");
            Forwarder.log(this, error == null ? "Sent a test code" : "Test failed: " + error);
            main.post(() -> {
                testButton.setEnabled(true);
                toast(error == null ? "Sent. Check your PC for the popup." : "Couldn't send: " + error);
                refresh();
            });
        }).start();
    }

    // ---------------------------------------------------------------- permissions

    private boolean hasSms() {
        return Build.VERSION.SDK_INT < 23
                || checkSelfPermission(Manifest.permission.RECEIVE_SMS) == PackageManager.PERMISSION_GRANTED;
    }

    private boolean ignoresBattery() {
        if (Build.VERSION.SDK_INT < 23) return true;
        PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
        return pm != null && pm.isIgnoringBatteryOptimizations(getPackageName());
    }

    /**
     * True once Android has stopped showing the permission prompt: either "Don't allow" was chosen
     * twice, or (for apps installed from a browser) the permission is a "restricted setting".
     */
    private boolean smsBlocked() {
        return !hasSms() && Forwarder.prefs(this).getBoolean("asked_sms", false)
                && !shouldShowRequestPermissionRationale(Manifest.permission.RECEIVE_SMS);
    }

    private void askForSms() {
        if (hasSms()) return;
        if (smsBlocked()) {
            openAppSettings();
            return;
        }
        Forwarder.prefs(this).edit().putBoolean("asked_sms", true).apply();
        requestPermissions(new String[]{Manifest.permission.RECEIVE_SMS}, SMS_REQUEST);
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        refresh();
    }

    private void askForBattery() {
        if (ignoresBattery()) return;
        try {
            Intent i = new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS);
            i.setData(Uri.parse("package:" + getPackageName()));
            startActivity(i);
        } catch (Exception e) {
            startActivity(new Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS));
        }
    }

    /** Android's notification access page, opened straight at this app where the phone allows it. */
    private void openNotificationAccess() {
        android.content.ComponentName me = new android.content.ComponentName(this, NotificationReader.class);
        if (Build.VERSION.SDK_INT >= 30) {
            try {
                Intent i = new Intent(Settings.ACTION_NOTIFICATION_LISTENER_DETAIL_SETTINGS);
                i.putExtra(Settings.EXTRA_NOTIFICATION_LISTENER_COMPONENT_NAME, me.flattenToString());
                startActivity(i);
                return;
            } catch (Exception ignored) {
                // fall through to the full list
            }
        }
        startActivity(new Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS));
        toast("Find OTP Grabber in the list and turn it on.");
    }

    private void openAppSettings() {
        Intent i = new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS);
        i.setData(Uri.parse("package:" + getPackageName()));
        startActivity(i);
    }

    // ---------------------------------------------------------------- state

    private void refresh() {
        boolean sms = hasSms();
        boolean battery = ignoresBattery();
        String url = Forwarder.url(this);
        boolean paired = !url.isEmpty();

        int inboxes = Accounts.list(this).size(), problems = 0;
        for (Accounts.Account a : Accounts.list(this)) {
            String[] st = Accounts.STATUS.get(a.email);
            if (st != null && st[0].equals("error")) problems++;
        }
        StringBuilder what = new StringBuilder();
        if (inboxes > 0) what.append(inboxes == 1 ? "your inbox" : inboxes + " inboxes");
        if (sms) what.append(what.length() > 0 ? ", " : "").append("texts");
        if (NotificationReader.enabled(this)) what.append(what.length() > 0 ? ", " : "").append("WhatsApp");
        if (problems > 0) {
            statusLine.setText(problems == 1 ? "An inbox needs attention" : problems + " inboxes need attention");
            statusLine.setTextColor(RED);
            statusDetail.setText("See Email accounts below.");
        } else if (what.length() > 0) {
            statusLine.setText("Watching " + what);
            statusLine.setTextColor(ACCENT);
            statusDetail.setText((paired ? "Linked with your PC at " + Uri.parse(url).getHost() + ". "
                    : "Works on its own, even with your PC off. ") + "You can close this app.");
        } else {
            statusLine.setText("Not watching anything yet");
            statusLine.setTextColor(AMBER);
            statusDetail.setText("Add an inbox below, or allow reading texts.");
        }
        renderAccounts();

        smsState.setText(sms ? "\u2713 Allowed" : "Not allowed yet");
        smsState.setTextColor(sms ? ACCENT : AMBER);
        boolean blocked = smsBlocked();
        smsButton.setVisibility(sms ? View.GONE : View.VISIBLE);
        smsButton.setText(blocked ? "Open App info" : "Allow");
        smsHelp.setVisibility(blocked ? View.VISIBLE : View.GONE);
        if (blocked) smsState.setText("Blocked by Android");

        batteryState.setText(battery ? "\u2713 Unrestricted" : "Recommended");
        batteryState.setTextColor(battery ? ACCENT : MUTED);
        batteryButton.setVisibility(battery ? View.GONE : View.VISIBLE);

        boolean whatsapp = NotificationReader.enabled(this);
        whatsappState.setText(whatsapp ? "\u2713 On" : "Off");
        whatsappState.setTextColor(whatsapp ? ACCENT : MUTED);
        whatsappButton.setText(whatsapp ? "Turn off" : "Turn on");
        whatsappHidden.setVisibility(whatsapp && !NotificationReader.canSeeCodes(this) ? View.VISIBLE : View.GONE);
        whatsappOff.setVisibility(whatsapp && NotificationReader.whatsappWithNotificationsOff(this) != null
                ? View.VISIBLE : View.GONE);

        if (paired && urlField.getText().length() == 0) urlField.setText(url);
        testButton.setEnabled(paired);
        testButton.setAlpha(paired ? 1f : 0.4f);

        notifyWarning.setVisibility(canNotify() ? View.GONE : View.VISIBLE);

        String[] lines = Forwarder.recent(this);
        logView.setText(lines.length == 0 ? "Nothing sent yet." : String.join("\n", lines));
    }

    // ---------------------------------------------------------------- layout

    private View build() {
        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(BG);
        scroll.setFillViewport(true);
        LinearLayout page = column();
        page.setPadding(dp(20), dp(20), dp(20), dp(28));
        scroll.addView(page);

        // Stay clear of the status and navigation bars (the app is drawn edge to edge).
        scroll.setOnApplyWindowInsetsListener((v, insets) -> {
            int top, bottom;
            if (Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets bars = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.ime());
                top = bars.top;
                bottom = bars.bottom;
            } else {
                top = insets.getSystemWindowInsetTop();
                bottom = insets.getSystemWindowInsetBottom();
            }
            v.setPadding(0, top, 0, bottom);
            return insets;
        });

        TextView title = text("OTP Grabber", 24, FG, true);
        page.addView(title);
        TextView subtitle = text("Grabs verification codes from your email, texts and WhatsApp. Works on its own, "
                + "and shares codes with OTP Grabber on your PC if you pair it.", 14, MUTED, false);
        subtitle.setPadding(0, dp(4), 0, dp(16));
        page.addView(subtitle);

        LinearLayout status = card(page);
        statusLine = text("", 17, ACCENT, true);
        status.addView(statusLine);
        statusDetail = text("", 13, MUTED, false);
        statusDetail.setPadding(0, dp(4), 0, 0);
        status.addView(statusDetail);

        // Latest code
        latestCard = card(page);
        latestCard.addView(text("LATEST CODE", 12, MUTED, true));
        latestCode = text("", 40, FG, true);
        latestCode.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
        latestCode.setPadding(0, dp(6), 0, dp(2));
        latestCard.addView(latestCode);
        latestMeta = text("", 13, MUTED, false);
        latestCard.addView(latestMeta);
        latestCard.addView(button("Copy code", true, v -> {
            String code = Forwarder.prefs(this).getString("last_code", "");
            if (!code.isEmpty() && Codes.copyToClipboard(this, code) && Build.VERSION.SDK_INT < 33) toast("Copied");
        }), spaced());

        // Email accounts (watched straight from the phone)
        accountsBox = section(page, "EMAIL ACCOUNTS");

        // Step 1
        LinearLayout s1 = step(page, "1", "Allow reading texts",
                "Only new texts are checked as they arrive. Nothing is stored, and texts only go to your PC if you pair it.");
        smsState = text("", 13, MUTED, false);
        s1.addView(smsState);
        smsButton = button("Allow", true, v -> askForSms());
        smsHelp = column();
        smsHelp.setBackground(rounded(BG, BORDER, 10));
        smsHelp.setPadding(dp(14), dp(12), dp(14), dp(12));
        TextView why = text("Android blocks this for apps that weren't installed from the Play Store. "
                + "To unblock it:", 13, FG, false);
        smsHelp.addView(why);
        String[] steps = {
                "Tap Open App info below.",
                "Tap \u22ee at the top right and choose Allow restricted settings. Confirm with your PIN or fingerprint.",
                "Tap Permissions \u2192 SMS \u2192 Allow.",
                "Come back to this app.",
        };
        for (int i = 0; i < steps.length; i++) {
            LinearLayout line = new LinearLayout(this);
            line.setOrientation(LinearLayout.HORIZONTAL);
            line.setPadding(0, dp(8), 0, 0);
            TextView n = text((i + 1) + ".", 13, ACCENT, true);
            line.addView(n, new LinearLayout.LayoutParams(dp(22), ViewGroup.LayoutParams.WRAP_CONTENT));
            TextView t = text(steps[i], 13, FG, false);
            line.addView(t, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
            smsHelp.addView(line);
        }
        TextView noOption = text("No \"Allow restricted settings\" in the \u22ee menu? Uninstall this app and "
                + "install it from your PC over USB instead (see \"Codes from your phone's texts\" in "
                + "OTP Grabber's README).", 12, MUTED, false);
        noOption.setPadding(0, dp(10), 0, 0);
        smsHelp.addView(noOption);
        s1.addView(smsHelp, fullWidth());
        s1.addView(smsButton, spaced());

        // Step 2
        LinearLayout s2 = step(page, "2", "Pair with your PC (optional)",
                "Shares codes between this phone and your PC. On your PC open OTP Grabber \u2192 Settings \u2192 "
                        + "Phone and scan the QR code with your camera, then tap Pair on the page that opens. "
                        + "Or type the address shown there:");
        urlField = new EditText(this);
        urlField.setHint("http://192.168.1.20:8765/sms?key=\u2026");
        urlField.setHintTextColor(HINT);
        urlField.setTextColor(FG);
        urlField.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        urlField.setSingleLine(true);
        urlField.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        urlField.setBackground(rounded(BG, BORDER, 8));
        urlField.setPadding(dp(12), dp(10), dp(12), dp(10));
        s2.addView(urlField, fullWidth());
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.addView(button("Save", true, v -> saveTypedUrl()));
        testButton = button("Send a test code", false, v -> sendTest(false));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.leftMargin = dp(10);
        row.addView(testButton, lp);
        s2.addView(row, spaced());

        // Step 3
        LinearLayout s3 = step(page, "3", "Keep working when the phone is idle",
                "Lets the app reach your PC while the screen is off. Choose Allow when asked.");
        batteryState = text("", 13, MUTED, false);
        s3.addView(batteryState);
        batteryButton = button("Allow", false, v -> askForBattery());
        s3.addView(batteryButton, spaced());

        // Step 4 (optional)
        LinearLayout s4 = step(page, "4", "WhatsApp codes (optional)",
                "Some sites send codes by WhatsApp. Turn on notification access for OTP Grabber and it "
                        + "passes on WhatsApp messages that look like codes. Other apps' notifications and "
                        + "your ordinary chats stay on the phone.");
        whatsappState = text("", 13, MUTED, false);
        s4.addView(whatsappState);
        whatsappButton = button("Turn on", false, v -> openNotificationAccess());
        s4.addView(whatsappButton, spaced());
        whatsappHidden = column();
        whatsappHidden.setPadding(0, dp(10), 0, 0);
        whatsappHidden.addView(text("Android hides codes in notifications from apps like this one, so WhatsApp codes "
                + "can't be read yet. To allow it, connect this phone to a PC with USB debugging and run:", 13, AMBER,
                false));
        TextView command = text(NotificationReader.ALLOW_COMMAND, 12, FG, false);
        command.setTypeface(android.graphics.Typeface.MONOSPACE);
        command.setTextIsSelectable(true);
        command.setPadding(0, dp(6), 0, 0);
        whatsappHidden.addView(command);
        whatsappHidden.addView(button("Copy command", false, v -> {
            ((android.content.ClipboardManager) getSystemService(CLIPBOARD_SERVICE)).setPrimaryClip(
                    android.content.ClipData.newPlainText("adb command", NotificationReader.ALLOW_COMMAND));
            toast("Copied");
        }), spaced());
        s4.addView(whatsappHidden);
        whatsappOff = column();
        whatsappOff.setPadding(0, dp(10), 0, 0);
        whatsappOff.addView(text("WhatsApp's notifications are turned off on this phone, so there's nothing for "
                + "OTP Grabber to read. Turn them on to get WhatsApp codes; you can set them to Silent if you "
                + "don't want alerts.", 13, AMBER, false));
        whatsappOff.addView(button("WhatsApp notification settings", false, v -> {
            String pkg = NotificationReader.whatsappWithNotificationsOff(this);
            try {
                startActivity(new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                        .putExtra(Settings.EXTRA_APP_PACKAGE, pkg == null ? "com.whatsapp" : pkg));
            } catch (Exception e) {
                toast("Open Settings \u2192 Apps \u2192 WhatsApp \u2192 Notifications");
            }
        }), spaced());
        s4.addView(whatsappOff);

        // On this phone
        LinearLayout box = section(page, "ON THIS PHONE");
        toggle(box, "Get codes from your PC", "When paired, codes your PC finds show up here too",
                "email_codes", true, on -> {
            CodeService.sync(this);
            if (on) askForNotifications(true);
            refresh();
        });
        divider(box);
        toggle(box, "Copy automatically", "Put new codes straight on this phone's clipboard",
                "copy", true, null);
        divider(box);
        toggle(box, "Only send texts that look like codes", "Leave this on so ordinary messages stay on your phone",
                "only_codes", true, null);

        // Notifications (the same settings as the PC app)
        box = section(page, "NOTIFICATIONS");
        notifyWarning = column();
        notifyWarning.setPadding(0, dp(12), 0, dp(4));
        notifyWarning.addView(text("Notifications are off for OTP Grabber, so codes can't pop up on this phone "
                + "(they're still copied).", 13, AMBER, false));
        notifyWarning.addView(button("Allow notifications", true, v -> askForNotifications(true)), spaced());
        box.addView(notifyWarning);
        toggle(box, "Popup", "Show a notification when a code arrives", "popup", true, on -> {
            popupControls.setAlpha(on ? 1f : 0.4f);
            if (on) askForNotifications(true);
        });
        popupControls = sliderRow(box, "Show for", 2, 30, Codes.popupSeconds(this), " sec", "popup_seconds",
                "Preview", v -> Codes.preview(this));
        popupControls.setAlpha(Codes.popup(this) ? 1f : 0.4f);
        divider(box);
        toggle(box, "Sound", "Play the chime with each new code", "sound", true, on -> {
            soundControls.setAlpha(on ? 1f : 0.4f);
            if (on) Codes.playSound(this);
        });
        soundControls = sliderRow(box, "Volume", 0, 100, Codes.volume(this), "%", "volume",
                "Test", v -> Codes.playSound(this));
        soundControls.setAlpha(Codes.sound(this) ? 1f : 0.4f);

        // Appearance
        box = section(page, "APPEARANCE");
        themePicker(box);
        divider(box);
        toggle(box, "Rounded corners", "Turn off for square corners everywhere", "rounded", true, on -> recreate());

        // Recent activity
        TextView recentTitle = text("RECENT", 12, MUTED, true);
        recentTitle.setPadding(dp(4), dp(18), 0, dp(8));
        page.addView(recentTitle);
        LinearLayout recent = card(page);
        logView = text("", 13, FG, false);
        logView.setLineSpacing(dp(3), 1f);
        recent.addView(logView);

        return scroll;
    }

    // ---------------------------------------------------------------- email accounts

    private void renderAccounts() {
        if (accountsBox == null) return;
        accountsBox.removeAllViews();
        java.util.List<Accounts.Account> all = Accounts.list(this);
        if (all.isEmpty()) {
            TextView none = text("Add your email so this phone can grab codes from it by itself, even when "
                    + "your PC is off.", 13, MUTED, false);
            none.setPadding(0, dp(12), 0, dp(4));
            accountsBox.addView(none);
        }
        for (Accounts.Account a : all) {
            if (accountsBox.getChildCount() > 0) divider(accountsBox);
            String[] st = Accounts.STATUS.get(a.email);
            String kind = st == null ? "connecting" : st[0];
            LinearLayout row = new LinearLayout(this);
            row.setOrientation(LinearLayout.HORIZONTAL);
            row.setGravity(Gravity.CENTER_VERTICAL);
            row.setPadding(0, dp(12), 0, dp(12));
            View dot = new View(this);
            int color = kind.equals("watching") ? ACCENT : kind.equals("error") ? RED : AMBER;
            dot.setBackground(rounded(color, 0, 5));
            LinearLayout.LayoutParams dp = new LinearLayout.LayoutParams(dp(9), dp(9));
            dp.rightMargin = dp(12);
            row.addView(dot, dp);
            LinearLayout words = column();
            TextView name = text(a.email, 15, FG, false);
            name.setSingleLine(true);
            name.setEllipsize(android.text.TextUtils.TruncateAt.END);
            words.addView(name);
            String sub = kind.equals("watching") ? a.host + "  \u00b7  " + a.folder
                    : st == null ? "Connecting\u2026" : st[1];
            words.addView(text(sub, 12, kind.equals("error") ? RED : kind.equals("watching") ? MUTED : AMBER, false));
            row.addView(words, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
            Button edit = small(button("Edit", false, v -> openAccountForm(a)));
            row.addView(edit, smallParams(8));
            Button remove = small(button("Remove", false, null));
            remove.setOnClickListener(v -> {
                if ("armed".equals(remove.getTag())) {
                    Accounts.remove(this, a.email);
                    CodeService.sync(this);
                    refresh();
                    return;
                }
                remove.setTag("armed");
                remove.setText("Confirm");
                remove.setBackground(rounded(RED, 0, 8));
                main.postDelayed(() -> {
                    remove.setTag(null);
                    remove.setText("Remove");
                    remove.setBackground(rounded(BUTTON, 0, 8));
                }, 3500);
            });
            row.addView(remove, smallParams(6));
            accountsBox.addView(row);
        }
        divider(accountsBox);
        LinearLayout addRow = new LinearLayout(this);
        addRow.setPadding(0, dp(10), 0, dp(12));
        addRow.addView(small(button(all.isEmpty() ? "+  Add your email" : "+  Add inbox", all.isEmpty(),
                v -> openAccountForm(null))));
        accountsBox.addView(addRow);
    }

    private Button small(Button b) {
        b.setMinHeight(dp(36));
        b.setMinimumHeight(dp(36));
        b.setPadding(dp(14), 0, dp(14), 0);
        return b;
    }

    private LinearLayout.LayoutParams smallParams(int leftMarginDp) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(36));
        lp.leftMargin = dp(leftMarginDp);
        return lp;
    }

    private EditText field(String hint, int inputType) {
        EditText e = new EditText(this);
        e.setHint(hint);
        e.setHintTextColor(HINT);
        e.setTextColor(FG);
        e.setTextSize(TypedValue.COMPLEX_UNIT_SP, 15);
        e.setSingleLine(true);
        e.setInputType(inputType);
        e.setBackground(rounded(BG, BORDER, 8));
        e.setPadding(dp(12), dp(10), dp(12), dp(10));
        return e;
    }

    private TextView label(String s) {
        TextView t = text(s, 12, MUTED, true);
        t.setPadding(0, dp(12), 0, dp(4));
        return t;
    }

    /** Add (account == null) or edit an inbox. Tests the login before saving. */
    private void openAccountForm(Accounts.Account account) {
        boolean editing = account != null;
        LinearLayout form = column();
        form.setPadding(dp(20), dp(8), dp(20), dp(4));
        TextView intro = text(editing ? "Change the details, or leave the password empty to keep the saved one."
                : "Use an app password: a separate password just for this app. You can use the same one as on "
                + "your PC.", 13, MUTED, false);
        form.addView(intro);

        form.addView(label("EMAIL"));
        EditText email = field("you@gmail.com", android.text.InputType.TYPE_CLASS_TEXT
                | android.text.InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS);
        form.addView(email);
        TextView help = text("", 12, MUTED, false);
        help.setPadding(0, dp(6), 0, 0);
        form.addView(help);

        form.addView(label("APP PASSWORD"));
        EditText password = field(editing ? "Saved (leave empty to keep it)" : "abcd efgh ijkl mnop",
                android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD);
        form.addView(password);

        form.addView(label("IMAP SERVER"));
        EditText host = field("imap.gmail.com", android.text.InputType.TYPE_CLASS_TEXT
                | android.text.InputType.TYPE_TEXT_VARIATION_URI);
        form.addView(host);
        form.addView(label("FOLDER"));
        EditText folder = field("INBOX", android.text.InputType.TYPE_CLASS_TEXT);
        form.addView(folder);

        TextView error = text("", 13, RED, false);
        error.setPadding(0, dp(10), 0, 0);
        form.addView(error);

        final boolean[] hostTouched = {editing};
        if (editing) {
            email.setText(account.email);
            host.setText(account.host);
            folder.setText(account.folder);
        } else {
            folder.setText("INBOX");
        }
        Runnable updateHelp = () -> {
            String e = email.getText().toString().trim();
            String d = Accounts.domain(e);
            if (Accounts.isMicrosoft(e)) {
                help.setText("Outlook and Hotmail don't allow app passwords any more. Forward your verification "
                        + "emails to another account and add that one.");
                help.setTextColor(AMBER);
            } else if (d.equals("gmail.com") || d.equals("googlemail.com")) {
                help.setText("Gmail: make one at myaccount.google.com/apppasswords (2-Step Verification must be on). "
                        + "Tap here to open it.");
                help.setTextColor(ACCENT);
            } else if (d.contains("yahoo") || d.equals("aol.com")) {
                help.setText("Make one in Account security \u2192 App passwords.");
                help.setTextColor(MUTED);
            } else if (d.equals("icloud.com") || d.equals("me.com") || d.equals("mac.com")) {
                help.setText("Make one at account.apple.com \u2192 Sign-In and Security \u2192 App-Specific Passwords.");
                help.setTextColor(MUTED);
            } else {
                help.setText("");
            }
            if (!hostTouched[0]) host.setText(Accounts.guessHost(e));
        };
        help.setOnClickListener(v -> {
            String d = Accounts.domain(email.getText().toString());
            if (d.equals("gmail.com") || d.equals("googlemail.com")) {
                startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse("https://myaccount.google.com/apppasswords")));
            }
        });
        email.addTextChangedListener(new android.text.TextWatcher() {
            public void beforeTextChanged(CharSequence c, int a, int b, int d) {}
            public void onTextChanged(CharSequence c, int a, int b, int d) {}
            public void afterTextChanged(android.text.Editable e) { updateHelp.run(); }
        });
        host.setOnFocusChangeListener((v, focus) -> { if (focus) hostTouched[0] = true; });
        updateHelp.run();

        ScrollView scroll = new ScrollView(this);
        scroll.addView(form);
        boolean light = Themes.current(this).light;
        android.app.AlertDialog dialog = new android.app.AlertDialog.Builder(this,
                light ? android.R.style.Theme_DeviceDefault_Light_Dialog_Alert
                        : android.R.style.Theme_DeviceDefault_Dialog_Alert)
                .setTitle(editing ? "Edit inbox" : "Add an inbox")
                .setView(scroll)
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Test & save", null)
                .create();
        dialog.setOnShowListener(d -> {
            Button save = dialog.getButton(android.app.AlertDialog.BUTTON_POSITIVE);
            save.setTextColor(ACCENT);
            dialog.getButton(android.app.AlertDialog.BUTTON_NEGATIVE).setTextColor(MUTED);
            save.setOnClickListener(v -> {
                String e = email.getText().toString().trim();
                String pw = password.getText().toString().replace(" ", "");
                String h = host.getText().toString().trim();
                String f = folder.getText().toString().trim().isEmpty() ? "INBOX" : folder.getText().toString().trim();
                if (!e.matches("[^@\\s]+@[^@\\s]+\\.[^@\\s]+")) { error.setText("Enter your full email address."); return; }
                if (h.isEmpty()) { error.setText("Enter the IMAP server."); return; }
                boolean sameAddress = editing && e.equalsIgnoreCase(account.email);
                if (!editing || !sameAddress) {
                    if (Accounts.find(this, e) != null) { error.setText("That inbox is already linked."); return; }
                }
                if (pw.isEmpty()) {
                    if (sameAddress) pw = Accounts.password(this, e);
                    if (pw == null || pw.isEmpty()) { error.setText("Enter the app password."); return; }
                }
                final String finalPw = pw;
                error.setTextColor(MUTED);
                error.setText("Testing the login\u2026");
                save.setEnabled(false);
                new Thread(() -> {
                    String problem = null;
                    try {
                        ImapWatcher.test(e, h, 993, f, finalPw);
                    } catch (ImapWatcher.LoginFailed ex) {
                        problem = "Login failed. Check the app password (it's not your normal password).";
                    } catch (java.io.IOException ex) {
                        problem = "Couldn't connect to " + h + ". Check the server name and your internet.";
                    } catch (RuntimeException ex) {
                        problem = "Something went wrong: " + ex.getMessage();
                    }
                    final String result = problem;
                    main.post(() -> {
                        save.setEnabled(true);
                        if (result != null) {
                            error.setTextColor(RED);
                            error.setText(result);
                            return;
                        }
                        Accounts.Account saved = new Accounts.Account();
                        saved.email = e;
                        saved.host = h;
                        saved.port = 993;
                        saved.folder = f;
                        Accounts.save(this, saved, finalPw, editing ? account.email : null);
                        CodeService.sync(this);
                        askForNotifications(false);
                        dialog.dismiss();
                        toast("Watching " + e);
                        refresh();
                    });
                }).start();
            });
        });
        dialog.show();
    }

    private interface OnToggle {
        void changed(boolean on);
    }

    private LinearLayout section(LinearLayout page, String title) {
        TextView t = text(title, 12, MUTED, true);
        t.setPadding(dp(4), dp(18), 0, 0);
        page.addView(t);
        LinearLayout c = card(page);
        c.setPadding(dp(16), dp(4), dp(16), dp(4));
        return c;
    }

    /** Dark status and navigation bar icons for a light theme, light ones for a dark theme. */
    @SuppressWarnings("deprecation")
    private void lightSystemBars(boolean light) {
        if (Build.VERSION.SDK_INT >= 30) {
            android.view.WindowInsetsController c = getWindow().getInsetsController();
            if (c != null) {
                int bars = android.view.WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                        | android.view.WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                c.setSystemBarsAppearance(light ? bars : 0, bars);
            }
        } else {
            View decor = getWindow().getDecorView();
            int flags = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
            decor.setSystemUiVisibility(light ? decor.getSystemUiVisibility() | flags
                    : decor.getSystemUiVisibility() & ~flags);
        }
    }

    private static void applyTheme(Themes.Palette p) {
        BG = p.bg;
        CARD = p.card;
        BORDER = p.border;
        FG = p.fg;
        MUTED = p.muted;
        HINT = p.hint;
        ACCENT = p.accent;
        AMBER = p.amber;
        RED = p.red;
        BUTTON = p.button;
        TRACK = p.track;
        KNOB = p.knob;
        KNOB_OFF = p.knobOff;
    }

    /** "Theme  [Default] [Cafe]": the chosen one is highlighted; picking another redraws the screen. */
    private void themePicker(LinearLayout box) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(0, dp(12), 0, dp(12));
        LinearLayout words = column();
        words.addView(text("Theme", 15, FG, false));
        TextView h = text("Colours for this screen and your code popups", 12, MUTED, false);
        h.setPadding(0, dp(2), dp(10), 0);
        words.addView(h);
        row.addView(words, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        String current = Themes.key(this);
        for (int i = 0; i < Themes.KEYS.length; i++) {
            String key = Themes.KEYS[i];
            Button b = button(Themes.NAMES[i], key.equals(current), v -> {
                if (!key.equals(Themes.key(this))) {
                    Themes.set(this, key);
                    recreate();
                }
            });
            b.setMinHeight(dp(36));
            b.setMinimumHeight(dp(36));
            b.setPadding(dp(14), 0, dp(14), 0);
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(36));
            lp.leftMargin = dp(6);
            row.addView(b, lp);
        }
        box.addView(row);
    }

    private void divider(LinearLayout box) {
        View d = new View(this);
        d.setBackgroundColor(BORDER);
        box.addView(d, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(1)));
    }

    /** A setting row: title, hint and a switch saved under `key`. */
    private void toggle(LinearLayout box, String title, String hint, String key, boolean def, OnToggle onChange) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(0, dp(12), 0, dp(12));
        LinearLayout words = column();
        words.addView(text(title, 15, FG, false));
        TextView h = text(hint, 12, MUTED, false);
        h.setPadding(0, dp(2), dp(10), 0);
        words.addView(h);
        row.addView(words, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        Switch sw = new Switch(this);
        int[][] states = {{android.R.attr.state_checked}, {}};
        sw.setThumbTintList(new ColorStateList(states, new int[]{KNOB, KNOB_OFF}));
        sw.setTrackTintList(new ColorStateList(states, new int[]{ACCENT, TRACK}));
        sw.setChecked(Forwarder.prefs(this).getBoolean(key, def));
        sw.setOnCheckedChangeListener((b, on) -> {
            Forwarder.prefs(this).edit().putBoolean(key, on).apply();
            if (onChange != null) onChange.changed(on);
        });
        row.setOnClickListener(v -> sw.toggle());
        row.addView(sw);
        box.addView(row);
    }

    /** "Volume [-----o--] 67% [Test]": a slider saved under `key` (saved and previewed when let go). */
    private LinearLayout sliderRow(LinearLayout box, String name, int lo, int hi, int value, String unit, String key,
                                   String buttonLabel, View.OnClickListener onButton) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(0, 0, 0, dp(12));
        row.addView(text(name, 13, MUTED, false));
        SeekBar bar = new SeekBar(this);
        bar.setMax(hi - lo);
        bar.setProgress(Math.max(0, Math.min(hi - lo, value - lo)));
        bar.setProgressTintList(ColorStateList.valueOf(ACCENT));
        bar.setThumbTintList(ColorStateList.valueOf(KNOB));
        bar.setProgressBackgroundTintList(ColorStateList.valueOf(TRACK));
        row.addView(bar, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        TextView label = text(value + unit, 13, FG, false);
        label.setGravity(Gravity.END);
        row.addView(label, new LinearLayout.LayoutParams(dp(52), ViewGroup.LayoutParams.WRAP_CONTENT));
        Button b = button(buttonLabel, false, onButton);
        b.setMinHeight(dp(36));
        b.setMinimumHeight(dp(36));
        b.setPadding(dp(14), 0, dp(14), 0);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(36));
        lp.leftMargin = dp(8);
        row.addView(b, lp);
        bar.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override
            public void onProgressChanged(SeekBar s, int progress, boolean fromUser) {
                label.setText((progress + lo) + unit);
            }

            @Override
            public void onStartTrackingTouch(SeekBar s) {}

            @Override
            public void onStopTrackingTouch(SeekBar s) {
                Forwarder.prefs(MainActivity.this).edit().putInt(key, s.getProgress() + lo).apply();
                onButton.onClick(b);  // hear / see the new setting
            }
        });
        box.addView(row);
        return row;
    }

    private LinearLayout step(LinearLayout page, String number, String heading, String body) {
        LinearLayout c = card(page);
        LinearLayout head = new LinearLayout(this);
        head.setOrientation(LinearLayout.HORIZONTAL);
        head.setGravity(Gravity.CENTER_VERTICAL);
        TextView badge = text(number, 13, BG, true);
        badge.setGravity(Gravity.CENTER);
        badge.setBackground(rounded(ACCENT, 0, 12));
        head.addView(badge, new LinearLayout.LayoutParams(dp(24), dp(24)));
        TextView h = text(heading, 16, FG, true);
        h.setPadding(dp(10), 0, 0, 0);
        head.addView(h);
        c.addView(head);
        TextView b = text(body, 13, MUTED, false);
        b.setPadding(0, dp(8), 0, dp(8));
        c.addView(b);
        return c;
    }

    private LinearLayout card(LinearLayout page) {
        LinearLayout c = column();
        c.setBackground(rounded(CARD, 0, 14));
        c.setPadding(dp(16), dp(14), dp(16), dp(16));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(10);
        page.addView(c, lp);
        return c;
    }

    private LinearLayout column() {
        LinearLayout l = new LinearLayout(this);
        l.setOrientation(LinearLayout.VERTICAL);
        return l;
    }

    private TextView text(String s, int sp, int color, boolean bold) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        t.setTextColor(color);
        if (bold) t.setTypeface(Typeface.DEFAULT_BOLD);
        return t;
    }

    private Button button(String label, boolean primary, View.OnClickListener onClick) {
        Button b = new Button(this);
        b.setText(label);
        b.setAllCaps(false);
        b.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        b.setTypeface(Typeface.DEFAULT_BOLD);
        b.setTextColor(primary ? BG : FG);
        b.setBackground(rounded(primary ? ACCENT : BUTTON, 0, 8));
        b.setPadding(dp(18), 0, dp(18), 0);
        b.setMinHeight(dp(42));
        b.setMinimumHeight(dp(42));
        b.setStateListAnimator(null);
        b.setOnClickListener(onClick);
        return b;
    }

    private LinearLayout.LayoutParams fullWidth() {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(8);
        return lp;
    }

    private LinearLayout.LayoutParams spaced() {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(8);
        return lp;
    }

    private GradientDrawable rounded(int fill, int stroke, int radiusDp) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(fill);
        d.setCornerRadius(Forwarder.prefs(this).getBoolean("rounded", true) ? dp(radiusDp) : 0);
        if (stroke != 0) d.setStroke(dp(1), stroke);
        return d;
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private void toast(String s) {
        Toast.makeText(this, s, Toast.LENGTH_LONG).show();
    }
}
