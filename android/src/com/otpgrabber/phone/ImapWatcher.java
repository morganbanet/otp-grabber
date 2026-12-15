package com.otpgrabber.phone;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.text.ParseException;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import javax.net.ssl.SSLParameters;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.SSLSocketFactory;

/**
 * Watches one mailbox for verification emails, like the PC app does, but with IMAP IDLE so the mail
 * server tells the phone about new mail instead of the phone asking every few seconds (much kinder to
 * the battery). Opens the folder read-only and never marks anything as read. Plain Java, so it can be
 * tested on a PC.
 */
public final class ImapWatcher implements Runnable {
    public interface Listener {
        void onCode(String account, String code, String sender, String subject, String messageKey);

        /** kind: connecting, watching, retrying or error. */
        void onStatus(String account, String kind, String message);
    }

    public static final class LoginFailed extends IOException {
        LoginFailed(String m) { super(m); }
    }

    static final long MAX_AGE_MS = 10 * 60 * 1000;      // ignore older mail (same as the PC)
    static final long LOOKBACK_MS = 2 * 60 * 1000;      // on start, also check mail from the last 2 minutes
    static int idleRefreshMs = 9 * 60 * 1000;           // servers drop idle connections after ~10-30 min
    static int pollMs = 20 * 1000;                      // for servers without IDLE
    static final int MAX_BYTES = 400_000;               // the code is near the top; skip huge attachments
    static boolean useTls = true;                       // tests use a plain local fake server

    private final String email, host, folder, password;
    private final int port;
    private final Listener listener;
    private volatile boolean running = true;
    private volatile Socket socket;
    private long uidValidity = -1, last = -1;

    public ImapWatcher(String email, String host, int port, String folder, String password, Listener listener) {
        this.email = email;
        this.host = host;
        this.port = port;
        this.folder = folder == null || folder.isEmpty() ? "INBOX" : folder;
        this.password = password;
        this.listener = listener;
    }

    public void stop() {
        running = false;
        closeQuietly();
    }

    /** Log in and open the folder, then disconnect. For "Test & save". Throws LoginFailed or IOException. */
    public static void test(String email, String host, int port, String folder, String password) throws IOException {
        ImapWatcher w = new ImapWatcher(email, host, port, folder, password, null);
        try {
            w.connect();
        } finally {
            w.closeQuietly();
        }
    }

    @Override
    public void run() {
        int backoff = 2;
        boolean first = true;
        while (running) {
            try {
                status("connecting", "Connecting…");
                long uidNext = connect();
                if (first || last < 0) {
                    last = uidNext - 1;
                    checkRecent(uidNext);
                    first = false;
                } else {
                    checkNew();  // mail that came in while we were disconnected
                }
                status("watching", "Watching");
                backoff = 2;
                watch();
            } catch (LoginFailed e) {
                status("error", "Login failed. Check the app password (Edit).");
                closeQuietly();
                sleep(30 * 60);  // don't hammer the server with a wrong password
            } catch (IOException | RuntimeException | LinkageError e) {
                if (!running) break;
                status("retrying", "Reconnecting…");
                closeQuietly();
                sleep(backoff);
                backoff = Math.min(backoff * 2, 120);
            }
        }
        closeQuietly();
    }

    // ---------------------------------------------------------------- the watching

    private boolean canIdle;

    private void watch() throws IOException {
        while (running) {
            if (!canIdle) {
                sleepMs(pollMs);
                command("NOOP");
                checkNew();
                continue;
            }
            String tag = nextTag();
            send(tag + " IDLE");
            String cont = readLine();
            if (!cont.startsWith("+")) throw new IOException("IDLE refused: " + cont);
            boolean newMail = false;
            socket.setSoTimeout(idleRefreshMs);
            try {
                while (running && !newMail) {
                    String line = readLine();
                    if (line.startsWith("* BYE")) throw new IOException("server closed the connection");
                    if (line.matches("\\* \\d+ (EXISTS|RECENT).*")) newMail = true;
                }
            } catch (SocketTimeoutException timeout) {
                // time to refresh the IDLE before the server gives up on us
            } finally {
                socket.setSoTimeout(60_000);
            }
            if (!running) return;
            send("DONE");
            readUntilTagged(tag);
            checkNew();
        }
    }

    /** Fetch and check every message newer than `last`. */
    private void checkNew() throws IOException {
        List<Response> found = command("UID SEARCH UID " + (last + 1) + ":*");
        List<Long> uids = new ArrayList<>();
        for (Response r : found) {
            if (!r.text.startsWith("* SEARCH")) continue;
            for (String part : r.text.substring(8).trim().split("\\s+")) {
                if (part.matches("\\d+") && Long.parseLong(part) > last) uids.add(Long.parseLong(part));
            }
        }
        java.util.Collections.sort(uids);
        for (long uid : uids) {
            check(uid, MAX_AGE_MS);
            last = Math.max(last, uid);
        }
    }

    /** On start: the last few messages, if they arrived in the last couple of minutes. */
    private void checkRecent(long uidNext) throws IOException {
        long from = Math.max(1, uidNext - 10);
        if (uidNext <= 1) return;
        for (Response r : command("UID FETCH " + from + ":* (UID INTERNALDATE)")) {
            long uid = num(r.text, "UID (\\d+)");
            long when = internalDate(r.text);
            if (uid > 0 && when > 0 && System.currentTimeMillis() - when <= LOOKBACK_MS) check(uid, LOOKBACK_MS);
        }
    }

    private void check(long uid, long maxAge) throws IOException {
        for (Response r : command("UID FETCH " + uid + " (UID INTERNALDATE BODY.PEEK[]<0." + MAX_BYTES + ">)")) {
            if (r.literals.isEmpty() || num(r.text, "UID (\\d+)") != uid) continue;
            long when = internalDate(r.text);
            if (when > 0 && System.currentTimeMillis() - when > maxAge) return;
            Mime.Message msg;
            String code;
            try {
                msg = Mime.parse(r.literals.get(r.literals.size() - 1));
                code = Extract.findCodeInMessage(msg);
            } catch (Throwable broken) {
                // One odd email must never stop the watching: skip it and carry on.
                status("watching", "Watching (skipped an email it couldn't read)");
                return;
            }
            if (code != null && listener != null) {
                listener.onCode(email, code, msg.from, msg.subject, email + ":" + uidValidity + ":" + uid);
            }
            return;
        }
    }

    // ---------------------------------------------------------------- connecting

    private long connect() throws IOException {
        closeQuietly();
        Socket s;
        if (useTls) {
            SSLSocket ssl = (SSLSocket) SSLSocketFactory.getDefault().createSocket();
            SSLParameters params = ssl.getSSLParameters();
            params.setEndpointIdentificationAlgorithm("HTTPS");  // check the certificate is for this host
            ssl.setSSLParameters(params);
            ssl.connect(new InetSocketAddress(host, port), 20_000);
            ssl.setSoTimeout(60_000);
            ssl.startHandshake();
            s = ssl;
        } else {
            s = new Socket();
            s.connect(new InetSocketAddress(host, port), 20_000);
            s.setSoTimeout(60_000);
        }
        socket = s;
        in = new BufferedInputStream(s.getInputStream());
        out = s.getOutputStream();
        String greeting = readLine();
        if (!greeting.startsWith("* OK") && !greeting.startsWith("* PREAUTH")) {
            throw new IOException("unexpected greeting: " + greeting);
        }
        try {
            command("LOGIN " + quote(email) + " " + quote(password));
        } catch (CommandFailed e) {
            throw new LoginFailed(e.getMessage());
        }
        canIdle = false;
        for (Response r : command("CAPABILITY")) {
            if (r.text.toUpperCase(Locale.ROOT).matches("\\* CAPABILITY.* IDLE( .*)?")) canIdle = true;
        }
        long uidNext = -1, validity = -1;
        for (Response r : command("EXAMINE " + quote(folder))) {  // read-only
            long n = num(r.text, "\\[UIDNEXT (\\d+)\\]");
            if (n > 0) uidNext = n;
            long v = num(r.text, "\\[UIDVALIDITY (\\d+)\\]");
            if (v > 0) validity = v;
        }
        if (validity != uidValidity) {
            uidValidity = validity;
            last = -1;  // the folder was rebuilt; old UIDs mean nothing now
        }
        if (uidNext < 0) {
            for (Response r : command("STATUS " + quote(folder) + " (UIDNEXT)")) {
                long n = num(r.text, "UIDNEXT (\\d+)");
                if (n > 0) uidNext = n;
            }
        }
        if (uidNext < 0) throw new IOException("server didn't say where new mail starts");
        return uidNext;
    }

    // ---------------------------------------------------------------- IMAP plumbing

    private static final class Response {
        final String text;
        final List<byte[]> literals;

        Response(String text, List<byte[]> literals) {
            this.text = text;
            this.literals = literals;
        }
    }

    static final class CommandFailed extends IOException {
        CommandFailed(String m) { super(m); }
    }

    private InputStream in;
    private OutputStream out;
    private int tagCounter;

    private String nextTag() {
        return "a" + (++tagCounter);
    }

    private List<Response> command(String cmd) throws IOException {
        String tag = nextTag();
        send(tag + " " + cmd);
        return readUntilTagged(tag);
    }

    private List<Response> readUntilTagged(String tag) throws IOException {
        List<Response> untagged = new ArrayList<>();
        while (true) {
            Response r = readResponse();
            if (r.text.startsWith(tag + " ")) {
                String rest = r.text.substring(tag.length() + 1);
                if (!rest.startsWith("OK")) throw new CommandFailed(rest);
                return untagged;
            }
            untagged.add(r);
        }
    }

    /** One response line, with any {n} literals read in. */
    private Response readResponse() throws IOException {
        StringBuilder text = new StringBuilder();
        List<byte[]> literals = new ArrayList<>();
        while (true) {
            String line = readLine();
            Matcher m = Pattern.compile("\\{(\\d+)\\}$").matcher(line);
            if (!m.find()) {
                text.append(line);
                return new Response(text.toString(), literals);
            }
            text.append(line, 0, m.start()).append("{literal}");
            int n = Integer.parseInt(m.group(1));
            byte[] data = new byte[n];
            int got = 0;
            while (got < n) {
                int r = in.read(data, got, n - got);
                if (r < 0) throw new IOException("connection closed");
                got += r;
            }
            literals.add(data);
        }
    }

    private String readLine() throws IOException {
        ByteArrayOutputStream buf = new ByteArrayOutputStream(128);
        int b;
        while ((b = in.read()) != -1) {
            if (b == '\n') break;
            buf.write(b);
        }
        if (b == -1 && buf.size() == 0) throw new IOException("connection closed");
        String line = new String(buf.toByteArray(), StandardCharsets.ISO_8859_1);
        return line.endsWith("\r") ? line.substring(0, line.length() - 1) : line;
    }

    private void send(String line) throws IOException {
        out.write((line + "\r\n").getBytes(StandardCharsets.UTF_8));
        out.flush();
    }

    static String quote(String s) {
        return "\"" + s.replace("\\", "\\\\").replace("\"", "\\\"") + "\"";
    }

    private static long num(String text, String regex) {
        Matcher m = Pattern.compile(regex, Pattern.CASE_INSENSITIVE).matcher(text);
        return m.find() ? Long.parseLong(m.group(1)) : -1;
    }

    static long internalDate(String text) {
        Matcher m = Pattern.compile("INTERNALDATE \"([^\"]+)\"", Pattern.CASE_INSENSITIVE).matcher(text);
        if (!m.find()) return -1;
        try {
            return new SimpleDateFormat("d-MMM-yyyy HH:mm:ss Z", Locale.US).parse(m.group(1).trim()).getTime();
        } catch (ParseException e) {
            return -1;
        }
    }

    private void status(String kind, String message) {
        if (listener != null) listener.onStatus(email, kind, message);
    }

    private void closeQuietly() {
        Socket s = socket;
        socket = null;
        if (s != null) {
            try {
                s.close();
            } catch (IOException ignored) {
                // already gone
            }
        }
    }

    private void sleep(int seconds) {
        sleepMs(seconds * 1000L);
    }

    private void sleepMs(long ms) {
        long end = System.currentTimeMillis() + ms;
        while (running && System.currentTimeMillis() < end) {
            try {
                Thread.sleep(Math.min(500, Math.max(1, end - System.currentTimeMillis())));
            } catch (InterruptedException e) {
                return;
            }
        }
    }
}
