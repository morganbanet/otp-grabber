package com.otpgrabber.phone;

import java.util.ArrayList;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Finds a one-time verification code in text. A line-by-line port of extract.py on the PC, so both
 * apps pick the same code from the same email. Plain Java (no Android classes) so it can be tested on a PC.
 */
public final class Extract {
    private Extract() {}

    /**
     * Makes \w and \d match any language's letters and digits, like Python. Desktop Java needs this flag;
     * Android always works that way and throws if the flag is passed.
     */
    private static final int UNICODE = unicodeFlag();

    private static int unicodeFlag() {
        try {
            Pattern.compile("\\w", Pattern.UNICODE_CHARACTER_CLASS);
            return Pattern.UNICODE_CHARACTER_CLASS;
        } catch (IllegalArgumentException e) {
            return 0;
        }
    }

    static final Pattern KEYWORD = Pattern.compile(
            "\\b(?:verification|verify|one[- ]?time|otp|passcode|pass code|security code|"
                    + "log-?in code|sign[- ]?in code|confirmation code|authentication|auth code|"
                    + "2fa|two[- ]factor|two[- ]step|mfa|code|pin)\\b",
            Pattern.CASE_INSENSITIVE);

    static final Pattern INTENT = Pattern.compile(
            "verif|one[- ]?time|\\botp\\b|passcode|security code|log ?in|sign[- ]?in|\\b2fa\\b|"
                    + "two[- ](?:factor|step)|authenticat|confirm|access code|your code|identity|\\bmfa\\b",
            Pattern.CASE_INSENSITIVE);

    static final Pattern NEGATIVE_BEFORE = Pattern.compile(
            "promo|coupon|discount|voucher|referral|gift|order|invoice|ticket|reference|ref\\b|"
                    + "ref\\.|ref:|account (?:no|number|ending)|ending in|zip|postal|tracking|case|"
                    + "phone|tel\\b|fax|call|suite|street|\\bst\\b|ave|copyright|©|id:|id\\s*#",
            Pattern.CASE_INSENSITIVE);

    static final Pattern CANDIDATE = Pattern.compile(
            "(?<![\\w#$£€¥/@+-])"
                    + "(?<!\\d[.,])"
                    + "(?<!\\d[ -])"
                    + "("
                    + "\\d{3}[ -]\\d{3}"
                    + "|[A-Z]-\\d{4,8}"
                    + "|\\d{4,8}"
                    + "|(?=[A-Z0-9]*\\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{5,8}"
                    + ")"
                    + "(?![\\w%/@-])"
                    + "(?![.,]\\d)"
                    + "(?![ -]\\d)",
            UNICODE);

    static final Pattern SPACED_DIGITS = Pattern.compile("(?<![\\w])\\d(?: \\d){3,7}(?![\\w])",
            UNICODE);
    static final Pattern URL = Pattern.compile("https?://\\S+|www\\.\\S+|\\S+@\\S+\\.\\S+");
    static final int MAX_DISTANCE = 250;

    // ---------------------------------------------------------------- HTML to text

    private static final String BLOCK = "p|div|br|tr|li|ul|ol|table|section|article|header|footer|center|"
            + "blockquote|h1|h2|h3|h4|h5|h6";

    public static String htmlToText(String html) {
        String s = html.replaceAll("(?is)<!--.*?-->", " ");
        s = s.replaceAll("(?is)<(style|script|head)\\b[^>]*>.*?</\\1\\s*>", " ");
        s = s.replaceAll("(?i)</?(?:" + BLOCK + ")\\b[^>]*>", "\n");
        s = s.replaceAll("(?i)</?(?:td|th)\\b[^>]*>", " ");
        s = s.replaceAll("(?s)<[^>]*>", "");
        return unescape(s);
    }

    private static final Pattern ENTITY = Pattern.compile("&(#x[0-9a-fA-F]+|#\\d+|[a-zA-Z]+);");

    static String unescape(String s) {
        Matcher m = ENTITY.matcher(s);
        StringBuffer out = new StringBuffer();
        while (m.find()) {
            String e = m.group(1), r;
            try {
                if (e.startsWith("#x") || e.startsWith("#X")) {
                    r = new String(Character.toChars(Integer.parseInt(e.substring(2), 16)));
                } else if (e.startsWith("#")) {
                    r = new String(Character.toChars(Integer.parseInt(e.substring(1))));
                } else {
                    switch (e.toLowerCase()) {
                        case "nbsp": r = " "; break;
                        case "amp": r = "&"; break;
                        case "lt": r = "<"; break;
                        case "gt": r = ">"; break;
                        case "quot": r = "\""; break;
                        case "apos": r = "'"; break;
                        case "copy": r = "©"; break;
                        case "zwnj": r = "‌"; break;
                        case "zwj": r = "‍"; break;
                        case "ndash": r = "–"; break;
                        case "mdash": r = "—"; break;
                        default: r = m.group(0);
                    }
                }
            } catch (IllegalArgumentException ex) {
                r = m.group(0);
            }
            m.appendReplacement(out, Matcher.quoteReplacement(r));
        }
        m.appendTail(out);
        return out.toString();
    }

    // ---------------------------------------------------------------- finding the code

    static String clean(String text) {
        text = text.replace(' ', ' ').replace("​", "").replace("‌", "");
        text = URL.matcher(text).replaceAll(" ");
        text = text.replaceAll("[ \\t\\r\\f\\u000B]+", " ");
        text = text.replaceAll("\\n\\s*\\n+", "\n");
        Matcher m = SPACED_DIGITS.matcher(text);
        StringBuffer out = new StringBuffer();
        while (m.find()) m.appendReplacement(out, m.group().replace(" ", ""));
        m.appendTail(out);
        return out.toString();
    }

    static String normalize(String token) {
        if (token.matches("[A-Z]-\\d{4,8}")) return token.substring(2);
        if (token.matches("\\d{3}[ -]\\d{3}")) return token.substring(0, 3) + token.substring(4);
        return token;
    }

    private static Double score(String text, int start, int end, String token, List<int[]> keywords) {
        int distance = Integer.MAX_VALUE;
        for (int[] k : keywords) {
            int d = k[1] <= start ? start - k[1] : k[0] >= end ? k[0] - end : 0;
            distance = Math.min(distance, d);
        }
        if (distance > MAX_DISTANCE) return null;
        double score = distance;

        String before = text.substring(Math.max(0, start - 30), start);
        if (NEGATIVE_BEFORE.matcher(before).find()) score += 400;
        if (token.matches("(?:19|20)\\d\\d")) score += 150;

        boolean digitsOnly = token.matches("\\d+");
        if (digitsOnly && token.length() == 6) score -= 15;
        if (!digitsOnly && !token.matches("[A-Z]-\\d+|\\d{3}[ -]\\d{3}")) score += 40;

        int lineStart = text.lastIndexOf('\n', start - 1) + 1;
        int lineEnd = text.indexOf('\n', end);
        String line = text.substring(lineStart, lineEnd == -1 ? text.length() : lineEnd).trim();
        while (line.endsWith(".")) line = line.substring(0, line.length() - 1);
        if (line.equals(token)) score -= 60;
        return score;
    }

    /** The most likely verification code in a block of text, or null. */
    public static String findCode(String text) {
        if (text == null) return null;
        text = clean(text);
        List<int[]> keywords = new ArrayList<>();
        Matcher k = KEYWORD.matcher(text);
        while (k.find()) keywords.add(new int[]{k.start(), k.end()});
        if (keywords.isEmpty()) return null;

        double best = Double.MAX_VALUE;
        String bestToken = null;
        Matcher m = CANDIDATE.matcher(text);
        while (m.find()) {
            Double s = score(text, m.start(1), m.end(1), m.group(1), keywords);
            if (s == null || s >= 300) continue;
            if (s < best) {
                best = s;
                bestToken = m.group(1);
            }
        }
        return bestToken == null ? null : normalize(bestToken);
    }

    /** The code in an email, or null: it has to read like a login/verification email first. */
    public static String findCodeInMessage(Mime.Message msg) {
        List<String> bodies = new ArrayList<>(msg.plain);
        for (String h : msg.html) bodies.add(htmlToText(h));
        boolean intent = INTENT.matcher(msg.subject).find();
        for (String b : bodies) {
            if (intent) break;
            intent = INTENT.matcher(b.length() > 3000 ? b.substring(0, 3000) : b).find();
        }
        if (!intent) return null;
        String code = findCode(msg.subject);
        if (code != null) return code;
        for (String b : bodies) {
            code = findCode(b);
            if (code != null) return code;
        }
        return null;
    }
}
