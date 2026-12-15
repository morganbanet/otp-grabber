package com.otpgrabber.phone;

import java.util.HashMap;
import java.util.Map;

/**
 * Decides whether a code that just turned up is a new one, or another copy of one already shown
 * (the same rule as the PC app's RecentCodes).
 *
 * Codes are remembered per source (this phone's texts, WhatsApp, an inbox, the PC). Each source reports
 * each message once, so the same code from the same source a while later is a real repeat: the site sent
 * the code again, and it is shown again. Copies are told apart three ways:
 *   - the same message seen before (an inbox re-checked after the app restarts),
 *   - the same source repeating itself within a few seconds (the PC answering with the code we just sent), and
 *   - a source catching up with another that already had it (the PC passing back this phone's own text).
 *
 * Plain Java (no Android classes) so it can be tested on a PC. The memory is a string, saved in the prefs.
 */
final class Recent {
    static final long ECHO_MS = 10_000;
    static final long MEMORY_MS = 10 * 60_000;

    private Recent() {}

    /** What record() decided, and the memory to save. */
    static final class Result {
        final boolean isNew;
        final String memory;

        Result(boolean isNew, String memory) {
            this.isNew = isNew;
            this.memory = memory;
        }
    }

    static Result record(String memory, String code, String source, String messageKey, long now) {
        StringBuilder keep = new StringBuilder();
        Map<String, Integer> counts = new HashMap<>();
        boolean copy = false;
        for (String line : (memory == null ? "" : memory).split("\n")) {
            String[] f = line.split("\t", -1);
            if (f.length < 4) continue;
            long when;
            try {
                when = Long.parseLong(f[0]);
            } catch (NumberFormatException e) {
                continue;
            }
            if (now - when >= MEMORY_MS || when > now) continue;  // forgotten (or the clock moved back)
            keep.append(line).append('\n');
            if (messageKey != null && !messageKey.isEmpty() && messageKey.equals(f[3])) copy = true;
            if (!f[1].equals(code)) continue;
            if (f[2].equals(source) && now - when < ECHO_MS) copy = true;
            Integer n = counts.get(f[2]);
            counts.put(f[2], n == null ? 1 : n + 1);
        }
        if (copy) return new Result(false, keep.toString());
        Integer mine = counts.remove(source);
        int most = 0;
        for (int n : counts.values()) most = Math.max(most, n);
        keep.append(now).append('\t').append(clean(code)).append('\t').append(clean(source)).append('\t')
                .append(clean(messageKey)).append('\n');
        return new Result(most <= (mine == null ? 0 : mine), keep.toString());
    }

    private static String clean(String s) {
        return s == null ? "" : s.replace('\t', ' ').replace('\n', ' ');
    }
}
