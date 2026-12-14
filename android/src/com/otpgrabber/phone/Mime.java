package com.otpgrabber.phone;

import java.io.ByteArrayOutputStream;
import java.nio.charset.Charset;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Base64;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Just enough of an email (MIME) reader to get the subject, sender and text parts. Plain Java. */
public final class Mime {
    private Mime() {}

    public static final class Message {
        public String subject = "";
        public String from = "";
        public final List<String> plain = new ArrayList<>();
        public final List<String> html = new ArrayList<>();
    }

    public static Message parse(byte[] raw) {
        Message msg = new Message();
        Part top = split(raw);
        msg.subject = decodeWords(top.headers.getOrDefault("subject", "")).trim();
        msg.from = describeSender(decodeWords(top.headers.getOrDefault("from", "")));
        walk(top, msg, 0);
        return msg;
    }

    private static final class Part {
        final Map<String, String> headers = new LinkedHashMap<>();
        byte[] body = new byte[0];
    }

    /** Headers (unfolded, lower-case names) and the raw body of one part. */
    private static Part split(byte[] raw) {
        Part p = new Part();
        int bodyStart = raw.length, i = 0;
        // the header block ends at the first empty line
        while (i < raw.length) {
            int eol = indexOf(raw, (byte) '\n', i);
            if (eol < 0) eol = raw.length;
            int len = eol - i;
            if (len > 0 && raw[eol - 1] == '\r') len--;
            if (len == 0) {
                bodyStart = Math.min(raw.length, eol + 1);
                break;
            }
            i = eol + 1;
            bodyStart = raw.length;
        }
        String headerText = new String(raw, 0, Math.min(bodyStart, raw.length), StandardCharsets.ISO_8859_1);
        String unfolded = headerText.replaceAll("\r?\n[ \t]+", " ");
        for (String line : unfolded.split("\r?\n")) {
            int colon = line.indexOf(':');
            if (colon <= 0) continue;
            String name = line.substring(0, colon).trim().toLowerCase(Locale.ROOT);
            if (!p.headers.containsKey(name)) p.headers.put(name, line.substring(colon + 1).trim());
        }
        p.body = java.util.Arrays.copyOfRange(raw, Math.min(bodyStart, raw.length), raw.length);
        return p;
    }

    private static void walk(Part part, Message msg, int depth) {
        String type = part.headers.getOrDefault("content-type", "text/plain");
        String mime = type.split(";", 2)[0].trim().toLowerCase(Locale.ROOT);
        String disposition = part.headers.getOrDefault("content-disposition", "").toLowerCase(Locale.ROOT);
        if (mime.startsWith("multipart/") && depth < 10) {
            String boundary = param(type, "boundary");
            if (boundary == null) return;
            for (byte[] child : splitMultipart(part.body, boundary)) walk(split(child), msg, depth + 1);
            return;
        }
        if (disposition.startsWith("attachment")) return;
        if (!mime.equals("text/plain") && !mime.equals("text/html")) return;
        byte[] data = decodeTransfer(part.body, part.headers.getOrDefault("content-transfer-encoding", ""));
        String text = new String(data, charset(param(type, "charset")));
        (mime.equals("text/plain") ? msg.plain : msg.html).add(text);
    }

    private static List<byte[]> splitMultipart(byte[] body, String boundary) {
        List<byte[]> parts = new ArrayList<>();
        String s = new String(body, StandardCharsets.ISO_8859_1);  // 1:1 with bytes
        String delim = "--" + boundary;
        int pos = s.indexOf(delim);
        while (pos >= 0) {
            int start = s.indexOf('\n', pos);
            if (start < 0 || s.startsWith("--", pos + delim.length())) break;
            start++;
            int next = s.indexOf("\n" + delim, start);
            int end = next < 0 ? s.length() : next;
            if (end > start && s.charAt(end - 1) == '\r') end--;
            parts.add(s.substring(start, Math.max(start, end)).getBytes(StandardCharsets.ISO_8859_1));
            pos = next < 0 ? -1 : next + 1;
        }
        return parts;
    }

    static byte[] decodeTransfer(byte[] body, String encoding) {
        String enc = encoding.trim().toLowerCase(Locale.ROOT);
        if (enc.equals("base64")) {
            String b = new String(body, StandardCharsets.ISO_8859_1).replaceAll("[^A-Za-z0-9+/=]", "");
            b = b.replaceAll("=+$", "");
            b = b.substring(0, b.length() - (b.length() % 4 == 1 ? 1 : 0));  // tolerate a cut-off message
            try {
                return Base64.getDecoder().decode(b + "==".substring(0, (4 - b.length() % 4) % 4));
            } catch (IllegalArgumentException e) {
                return body;
            }
        }
        if (enc.equals("quoted-printable")) return decodeQuotedPrintable(body, false);
        return body;
    }

    static byte[] decodeQuotedPrintable(byte[] in, boolean underscoreIsSpace) {
        ByteArrayOutputStream out = new ByteArrayOutputStream(in.length);
        for (int i = 0; i < in.length; i++) {
            byte b = in[i];
            if (b == '=' && i + 1 < in.length) {
                if (in[i + 1] == '\n') { i += 1; continue; }
                if (in[i + 1] == '\r' && i + 2 < in.length && in[i + 2] == '\n') { i += 2; continue; }
                if (i + 2 < in.length) {
                    int hi = Character.digit(in[i + 1], 16), lo = Character.digit(in[i + 2], 16);
                    if (hi >= 0 && lo >= 0) {
                        out.write(hi * 16 + lo);
                        i += 2;
                        continue;
                    }
                }
            }
            out.write(underscoreIsSpace && b == '_' ? ' ' : b);
        }
        return out.toByteArray();
    }

    private static final Pattern ENCODED_WORD = Pattern.compile("=\\?([^?]+)\\?([bBqQ])\\?([^?]*)\\?=");

    /** "=?UTF-8?B?...?=" pieces in headers. */
    static String decodeWords(String header) {
        // Headers were read byte-for-byte; raw 8-bit ones are almost always UTF-8.
        try {
            header = StandardCharsets.UTF_8.newDecoder()
                    .decode(java.nio.ByteBuffer.wrap(header.getBytes(StandardCharsets.ISO_8859_1))).toString();
        } catch (java.nio.charset.CharacterCodingException ignored) {
            // leave it as Latin-1
        }
        String h = header.replaceAll("\\?=\\s+=\\?", "?==?");  // spaces between encoded words don't count
        Matcher m = ENCODED_WORD.matcher(h);
        StringBuffer out = new StringBuffer();
        while (m.find()) {
            String text;
            try {
                byte[] data = m.group(2).equalsIgnoreCase("b")
                        ? Base64.getMimeDecoder().decode(m.group(3))
                        : decodeQuotedPrintable(m.group(3).getBytes(StandardCharsets.ISO_8859_1), true);
                text = new String(data, charset(m.group(1).split("\\*")[0]));
            } catch (IllegalArgumentException e) {
                text = m.group(0);
            }
            m.appendReplacement(out, Matcher.quoteReplacement(text));
        }
        m.appendTail(out);
        return out.toString();
    }

    /** "Amazon <no-reply@amazon.com>" -> "Amazon"; a bare address stays as it is. */
    static String describeSender(String from) {
        Matcher m = Pattern.compile("^\\s*\"?([^\"<]*?)\"?\\s*<([^>]+)>").matcher(from);
        if (m.find()) return m.group(1).trim().isEmpty() ? m.group(2).trim() : m.group(1).trim();
        return from.trim();
    }

    static String param(String header, String name) {
        Matcher m = Pattern.compile("(?i);\\s*" + name + "\\s*=\\s*(?:\"([^\"]*)\"|([^;\\s]+))").matcher(header);
        return m.find() ? (m.group(1) != null ? m.group(1) : m.group(2)) : null;
    }

    static Charset charset(String name) {
        if (name == null) return StandardCharsets.UTF_8;
        try {
            String n = name.trim().toLowerCase(Locale.ROOT);
            if (n.equals("us-ascii") || n.equals("ascii")) return StandardCharsets.UTF_8;
            return Charset.forName(n);
        } catch (RuntimeException e) {
            return StandardCharsets.UTF_8;
        }
    }

    private static int indexOf(byte[] a, byte b, int from) {
        for (int i = from; i < a.length; i++) if (a[i] == b) return i;
        return -1;
    }
}
