import json
import os
import tempfile
import unittest

from cava_overlay.themes import (
    THEME_FORMAT,
    THEME_VERSION,
    ThemeHistory,
    delete_theme,
    export_theme_file,
    import_theme_file,
    list_themes,
    parse_theme_payload,
    rename_theme,
    sanitize_theme_values,
    save_theme,
)


class TestThemes(unittest.TestCase):
    def test_sanitize_clamps_and_strips_private_keys(self) -> None:
        raw = {
            "pill_style": "neon",
            "pill_opacity": 99.0,
            "pill_border_width": -3.0,
            "font_family": "JetBrains Mono",
            "font_size": 100,
            "eq_style": "bad_style",
            "eq_color_mode": "custom",
            "eq_alpha": 0.01,
            "sp_dc": "secret-cookie",
            "language": "ru",
            "wp_enabled": False,
        }
        clean = sanitize_theme_values(raw)
        self.assertEqual(clean["pill_style"], "neon")
        self.assertEqual(clean["pill_opacity"], 1.0)
        self.assertEqual(clean["pill_border_width"], 0.0)
        self.assertEqual(clean["font_family"], "JetBrains Mono")
        self.assertEqual(clean["font_size"], 28)
        self.assertNotIn("eq_style", clean)
        self.assertEqual(clean["eq_color_mode"], "custom")
        self.assertEqual(clean["eq_alpha"], 0.2)
        self.assertNotIn("sp_dc", clean)
        self.assertNotIn("language", clean)
        self.assertNotIn("wp_enabled", clean)

    def test_save_list_rename_delete_export_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            themes_dir = os.path.join(tmp, "themes")
            saved = save_theme("Midnight Neon", {"pill_style": "neon", "font_family": "Inter", "font_size": 14}, themes_dir=themes_dir)
            items = list_themes(themes_dir)
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["name"], "Midnight Neon")

            renamed = rename_theme(saved["path"], "Blue Night", themes_dir=themes_dir)
            self.assertEqual(renamed["name"], "Blue Night")
            self.assertEqual(list_themes(themes_dir)[0]["name"], "Blue Night")

            exp_path = export_theme_file(os.path.join(tmp, "exported"), "Blue Night", renamed["settings"])
            self.assertTrue(exp_path.endswith(".kava.json"))
            with open(exp_path, encoding="utf-8") as f:
                data = json.load(f)
            self.assertEqual(data["format"], THEME_FORMAT)
            self.assertEqual(data["version"], THEME_VERSION)

            imp = import_theme_file(exp_path, themes_dir=themes_dir)
            self.assertEqual(imp["name"], "Blue Night 2")
            self.assertEqual(len(list_themes(themes_dir)), 2)

            self.assertTrue(delete_theme(imp["path"]))
            self.assertEqual(len(list_themes(themes_dir)), 1)

    def test_parse_rejects_bad_payload(self) -> None:
        with self.assertRaises(ValueError):
            parse_theme_payload(["not", "a", "dict"])
        with self.assertRaises(ValueError):
            parse_theme_payload({"format": "other-app", "settings": {"pill_style": "neon"}})
        with self.assertRaises(ValueError):
            parse_theme_payload({"settings": {"unknown_key": 123}})

    def test_history_undo_redo(self) -> None:
        h = ThemeHistory(limit=5)
        h.push({"pill_radius": 10})
        h.push({"pill_radius": 10})  # duplicate ignored
        h.push({"pill_radius": 14})
        self.assertTrue(h.can_undo())
        self.assertFalse(h.can_redo())

        s1 = h.undo({"pill_radius": 20})
        self.assertEqual(s1, {"pill_radius": 14})
        self.assertTrue(h.can_redo())

        s2 = h.undo(s1)
        self.assertEqual(s2, {"pill_radius": 10})
        self.assertIsNone(h.undo(s2))

        r1 = h.redo(s2)
        self.assertEqual(r1, {"pill_radius": 14})

        # Pushing clears redo stack
        h.push({"pill_radius": 16})
        self.assertFalse(h.can_redo())


if __name__ == "__main__":
    unittest.main()
