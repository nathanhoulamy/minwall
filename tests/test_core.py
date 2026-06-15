import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import minwall as app


class TodoTests(unittest.TestCase):
    def test_parse_todos_accepts_plain_open_and_done_lines(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "todos.txt"
            path.write_text(
                "\n".join(
                    [
                        "plain task",
                        "[ ] open task",
                        "[x] done task",
                        "[X] also done",
                        "# ignored",
                        "",
                    ]
                ),
                encoding="utf-8",
            )

            todos = app.parse_todos(path)

        self.assertEqual([todo.text for todo in todos], [
            "plain task",
            "open task",
            "done task",
            "also done",
        ])
        self.assertEqual([todo.done for todo in todos], [False, False, True, True])

    def test_write_todos_uses_checkbox_format(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "todos.txt"

            app.write_todos(
                path,
                [
                    app.Todo("open task"),
                    app.Todo("done task", done=True),
                ],
            )

            self.assertEqual(path.read_text(encoding="utf-8"), "[ ] open task\n[x] done task\n")


class ConfigTests(unittest.TestCase):
    def test_load_config_deep_merges_nested_sections(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "theme": "dark",
                        "themes": {
                            "dark": {
                                "accent": "#FFFFFF",
                            }
                        },
                        "layout": {
                            "mode": "tasks_center",
                            "tasks": {
                                "vertical": "center",
                            },
                        },
                        "ascii_art": {
                            "enabled": True,
                        },
                    }
                ),
                encoding="utf-8",
            )

            config = app.load_config(path)

        self.assertEqual(config["theme"], "dark")
        self.assertEqual(config["themes"]["dark"]["accent"], "#FFFFFF")
        self.assertEqual(config["themes"]["dark"]["name"], app.DEFAULTS["themes"]["dark"]["name"])
        self.assertEqual(config["layout"]["mode"], "tasks_center")
        self.assertEqual(config["layout"]["gap"], app.DEFAULTS["layout"]["gap"])
        self.assertEqual(config["layout"]["tasks"]["vertical"], "center")
        self.assertTrue(config["ascii_art"]["enabled"])
        self.assertEqual(config["ascii_art"]["font_size"], app.DEFAULTS["ascii_art"]["font_size"])

    def test_theme_for_resolves_system_theme(self):
        with patch.object(app, "current_system_theme", return_value="dark"):
            theme = app.theme_for({"theme": "system", "themes": app.DEFAULTS["themes"]})

        self.assertEqual(theme, app.DEFAULTS["themes"]["dark"])

    def test_theme_for_uses_supplied_appearance_without_shelling_out(self):
        with patch.object(app, "current_system_theme") as current_system_theme:
            theme = app.theme_for(
                {"theme": "system", "themes": app.DEFAULTS["themes"]},
                appearance="dark",
            )

        self.assertEqual(theme, app.DEFAULTS["themes"]["dark"])
        current_system_theme.assert_not_called()

    def test_theme_label_uses_supplied_appearance_without_shelling_out(self):
        with patch.object(app, "current_system_theme") as current_system_theme:
            label = app.theme_label({"theme": "system"}, appearance="dark")

        self.assertEqual(label, "system -> dark")
        current_system_theme.assert_not_called()


class UtilityTests(unittest.TestCase):
    def test_parse_color_requires_six_digit_hex(self):
        self.assertEqual(app.parse_color("#AABBCC"), (170, 187, 204))

        with self.assertRaises(ValueError):
            app.parse_color("#ABC")

    def test_file_digest_changes_with_file_contents(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "wallpaper.png"
            path.write_bytes(b"first")
            first = app.file_digest(path)
            path.write_bytes(b"second")
            second = app.file_digest(path)

        self.assertNotEqual(first, second)

    def test_parse_display_resolutions_extracts_retina_sizes(self):
        output = """
            Displays:
              Studio Display:
                Resolution: 5120 x 2880 Retina
              Color LCD:
                Resolution: 3024 x 1964 Retina
        """

        self.assertEqual(
            app.parse_display_resolutions(output),
            [(5120, 2880), (3024, 1964)],
        )

    def test_wallpaper_size_uses_explicit_legacy_config_values(self):
        with patch.object(app, "detected_wallpaper_size") as detected:
            size = app.wallpaper_size({"width": 1200, "height": 800})

        self.assertEqual(size, (1200, 800))
        detected.assert_not_called()

    def test_wallpaper_size_detects_when_size_is_not_configured(self):
        with patch.object(app, "detected_wallpaper_size", return_value=(2560, 1440)):
            size = app.wallpaper_size({})

        self.assertEqual(size, (2560, 1440))


if __name__ == "__main__":
    unittest.main()
