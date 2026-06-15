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


if __name__ == "__main__":
    unittest.main()
