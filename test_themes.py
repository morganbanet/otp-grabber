"""Checks on the panel's colour themes.  python -m unittest test_themes"""

import re
import unittest

import gui


class ThemeTests(unittest.TestCase):
    def test_every_theme_has_the_same_colours(self):
        keys = set(gui.THEMES["default"])
        for name, theme in gui.THEMES.items():
            self.assertEqual(set(theme), keys, name)
            self.assertIn(name, gui.THEME_NAMES)

    def test_colours_are_hex_and_unique_within_a_theme(self):
        # Switching themes recolours open windows by value, so two roles sharing a colour would get mixed up.
        for name, theme in gui.THEMES.items():
            for key, value in theme.items():
                self.assertRegex(value, re.compile(r"^#[0-9a-f]{6}$"), f"{name}.{key}")
            self.assertEqual(len(set(theme.values())), len(theme), f"{name} reuses a colour")

    def test_use_theme_sets_globals(self):
        try:
            gui.use_theme("cafe")
            self.assertEqual(gui.BG, gui.THEMES["cafe"]["bg"])
            self.assertEqual(gui.STATUS_COLORS["watching"], gui.THEMES["cafe"]["accent"])
            gui.use_theme("nonsense")
            self.assertEqual(gui.THEME["name"], "default")
            self.assertEqual(gui.BG, gui.THEMES["default"]["bg"])
        finally:
            gui.use_theme("default")


if __name__ == "__main__":
    unittest.main()
