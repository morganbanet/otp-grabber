package com.otpgrabber.phone;

import android.content.Context;

/** The app's colour themes. The choice is saved under "theme"; the screen recreates itself to apply it. */
final class Themes {
    static final String[] KEYS = {"default", "cafe"};
    static final String[] NAMES = {"Default", "Cafe"};

    /** One theme's colours (ARGB). */
    static final class Palette {
        final int bg, card, border, fg, muted, hint, accent, amber, red, button, track, knob, knobOff;
        final boolean light;  // dark text on a light background: status bar icons and dialogs follow it

        Palette(boolean light, int bg, int card, int border, int fg, int muted, int hint, int accent, int amber,
                int red, int button, int track, int knob, int knobOff) {
            this.light = light;
            this.bg = bg;
            this.card = card;
            this.border = border;
            this.fg = fg;
            this.muted = muted;
            this.hint = hint;
            this.accent = accent;
            this.amber = amber;
            this.red = red;
            this.button = button;
            this.track = track;
            this.knob = knob;
            this.knobOff = knobOff;
        }
    }

    static final Palette DEFAULT = new Palette(false,
            0xff14161b, 0xff1d2027, 0xff2a2e37, 0xffe9ebef, 0xff8a909b, 0xff5b616c,
            0xff3ddc97, 0xfff0b44c, 0xffef6b6b, 0xff2c3039, 0xff3a3f4a, 0xffffffff, 0xff9aa0aa);

    /** Light and creamy: beige and milk-foam backgrounds, espresso-brown text and a caramel accent. */
    static final Palette CAFE = new Palette(true,
            0xfff3e9da, 0xfffbf5ec, 0xffe6d7c2, 0xff3b2a1f, 0xff7a6350, 0xffa08a75,
            0xff9c5f2a, 0xffb07d12, 0xffb4483a, 0xffeadbc6, 0xffd2bfa6, 0xff9c5f2a, 0xffbfa88b);

    private Themes() {}

    static String key(Context c) {
        String k = Forwarder.prefs(c).getString("theme", "default");
        return "cafe".equals(k) ? "cafe" : "default";
    }

    static Palette current(Context c) {
        return "cafe".equals(key(c)) ? CAFE : DEFAULT;
    }

    static void set(Context c, String key) {
        Forwarder.prefs(c).edit().putString("theme", key).apply();
    }
}
