package com.otpgrabber.phone;

import android.content.Context;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/**
 * The inboxes this phone watches itself. App passwords are encrypted with a key that lives in the
 * phone's hardware-backed keystore (it can't be copied off the phone), and never leave the phone.
 */
final class Accounts {
    static final class Account {
        String email, host, folder;
        int port;

        JSONObject toJson() throws JSONException {
            return new JSONObject().put("email", email).put("host", host).put("port", port).put("folder", folder);
        }

        static Account fromJson(JSONObject o) {
            Account a = new Account();
            a.email = o.optString("email");
            a.host = o.optString("host");
            a.port = o.optInt("port", 993);
            a.folder = o.optString("folder", "INBOX");
            return a;
        }
    }

    /** Latest state of each watcher, for the screen: email -> {kind, message}. */
    static final Map<String, String[]> STATUS = new HashMap<>();

    private static final String KEY_ALIAS = "otp-grabber-app-passwords";

    static final Map<String, String> KNOWN_HOSTS = new HashMap<>();
    static {
        String[][] hosts = {
                {"gmail.com", "imap.gmail.com"}, {"googlemail.com", "imap.gmail.com"},
                {"yahoo.com", "imap.mail.yahoo.com"}, {"ymail.com", "imap.mail.yahoo.com"},
                {"icloud.com", "imap.mail.me.com"}, {"me.com", "imap.mail.me.com"}, {"mac.com", "imap.mail.me.com"},
                {"aol.com", "imap.aol.com"}, {"fastmail.com", "imap.fastmail.com"}, {"zoho.com", "imap.zoho.com"},
                {"gmx.com", "imap.gmx.com"}, {"gmx.net", "imap.gmx.net"},
        };
        for (String[] h : hosts) KNOWN_HOSTS.put(h[0], h[1]);
    }

    private Accounts() {}

    static String domain(String email) {
        int at = email.lastIndexOf('@');
        return at < 0 ? "" : email.substring(at + 1).trim().toLowerCase(Locale.ROOT);
    }

    static String guessHost(String email) {
        String d = domain(email);
        return KNOWN_HOSTS.containsKey(d) ? KNOWN_HOSTS.get(d) : d.isEmpty() ? "" : "imap." + d;
    }

    static boolean isMicrosoft(String email) {
        String d = domain(email);
        return d.equals("outlook.com") || d.equals("hotmail.com") || d.equals("live.com") || d.equals("msn.com")
                || d.startsWith("outlook.") || d.startsWith("hotmail.");
    }

    static List<Account> list(Context c) {
        List<Account> out = new ArrayList<>();
        try {
            JSONArray arr = new JSONArray(Forwarder.prefs(c).getString("accounts", "[]"));
            for (int i = 0; i < arr.length(); i++) out.add(Account.fromJson(arr.getJSONObject(i)));
        } catch (JSONException ignored) {
            // nothing saved yet
        }
        return out;
    }

    static Account find(Context c, String email) {
        for (Account a : list(c)) if (a.email.equalsIgnoreCase(email)) return a;
        return null;
    }

    /** Add or update (replacing `replaceEmail` if the address was changed), keeping the order. */
    static synchronized void save(Context c, Account account, String password, String replaceEmail) {
        List<Account> all = list(c);
        int at = -1;
        for (int i = 0; i < all.size(); i++) {
            String e = all.get(i).email;
            if (e.equalsIgnoreCase(account.email) || (replaceEmail != null && e.equalsIgnoreCase(replaceEmail))) {
                if (at < 0) at = i;
            }
        }
        all.removeIf(a -> a.email.equalsIgnoreCase(account.email)
                || (replaceEmail != null && a.email.equalsIgnoreCase(replaceEmail)));
        all.add(at < 0 ? all.size() : Math.min(at, all.size()), account);
        write(c, all);
        if (password != null) setPassword(c, account.email, password);
        if (replaceEmail != null && !replaceEmail.equalsIgnoreCase(account.email)) {
            Forwarder.prefs(c).edit().remove(passwordKey(replaceEmail)).apply();
        }
    }

    static synchronized void remove(Context c, String email) {
        List<Account> all = list(c);
        all.removeIf(a -> a.email.equalsIgnoreCase(email));
        write(c, all);
        Forwarder.prefs(c).edit().remove(passwordKey(email)).apply();
        STATUS.remove(email);
    }

    private static void write(Context c, List<Account> all) {
        JSONArray arr = new JSONArray();
        try {
            for (Account a : all) arr.put(a.toJson());
        } catch (JSONException ignored) {
            // can't happen with plain strings
        }
        Forwarder.prefs(c).edit().putString("accounts", arr.toString()).commit();
    }

    // ---------------------------------------------------------------- passwords

    private static String passwordKey(String email) {
        return "pw_" + email.toLowerCase(Locale.ROOT);
    }

    static String password(Context c, String email) {
        String stored = Forwarder.prefs(c).getString(passwordKey(email), null);
        if (stored == null) return null;
        try {
            String[] parts = stored.split(":", 2);
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.DECRYPT_MODE, key(), new GCMParameterSpec(128, Base64.decode(parts[0], Base64.NO_WRAP)));
            return new String(cipher.doFinal(Base64.decode(parts[1], Base64.NO_WRAP)), StandardCharsets.UTF_8);
        } catch (Exception e) {
            return null;  // key gone (e.g. app data restored elsewhere): ask for the password again
        }
    }

    private static void setPassword(Context c, String email, String password) {
        try {
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.ENCRYPT_MODE, key());
            String value = Base64.encodeToString(cipher.getIV(), Base64.NO_WRAP) + ":"
                    + Base64.encodeToString(cipher.doFinal(password.getBytes(StandardCharsets.UTF_8)), Base64.NO_WRAP);
            Forwarder.prefs(c).edit().putString(passwordKey(email), value).commit();
        } catch (Exception e) {
            throw new IllegalStateException("couldn't store the password securely", e);
        }
    }

    private static SecretKey key() throws Exception {
        KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
        ks.load(null);
        if (ks.containsAlias(KEY_ALIAS)) return ((KeyStore.SecretKeyEntry) ks.getEntry(KEY_ALIAS, null)).getSecretKey();
        KeyGenerator gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        gen.init(new KeyGenParameterSpec.Builder(KEY_ALIAS, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build());
        return gen.generateKey();
    }
}
