#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Nathan Houlamy
"""Render a minimal todo-list wallpaper and set it as the macOS desktop."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import re
import shlex
import shutil
import subprocess
import sys
import termios
import time
import tty
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

__version__ = "0.1.0"

APP_DIR = Path.home() / ".config" / "minwall"
DEFAULT_CONFIG = APP_DIR / "config.json"
DEFAULT_TODOS = APP_DIR / "todos.txt"
DEFAULT_ASCII = APP_DIR / "ascii.txt"
DEFAULT_OUTPUT = APP_DIR / "wallpaper.png"
APPLIED_DIR = APP_DIR / "applied"
LAUNCH_AGENT = Path.home() / "Library" / "LaunchAgents" / "com.minwall.watch.plist"
DEFAULT_CONFIG_TEMPLATE = Path(__file__).with_name("default_config.json")
INSTALLED_CONFIG_TEMPLATE = Path(sys.prefix) / "share" / "minwall" / "default_config.json"
FALLBACK_WALLPAPER_SIZE = (3024, 1964)


def load_default_config() -> dict:
    for template in (DEFAULT_CONFIG_TEMPLATE, INSTALLED_CONFIG_TEMPLATE):
        if template.exists():
            break
    else:
        raise SystemExit(
            "Missing default config template. Checked: "
            f"{DEFAULT_CONFIG_TEMPLATE}, {INSTALLED_CONFIG_TEMPLATE}"
        )
    with template.open("r", encoding="utf-8") as f:
        return json.load(f)


DEFAULTS = load_default_config()


@dataclass
class Todo:
    text: str
    done: bool = False


def deep_merge(base: dict, overrides: dict) -> dict:
    result = json.loads(json.dumps(base))
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def load_config(path: Path) -> dict:
    data = json.loads(json.dumps(DEFAULTS))
    if path.exists():
        with path.open("r", encoding="utf-8") as f:
            user_data = json.load(f)
            data.update(user_data)
            data["themes"] = json.loads(json.dumps(DEFAULTS["themes"]))
            for theme_name, theme_values in user_data.get("themes", {}).items():
                existing = data["themes"].get(theme_name, {})
                if isinstance(theme_values, dict):
                    data["themes"][theme_name] = {**existing, **theme_values}
            if isinstance(user_data.get("layout"), dict):
                data["layout"] = deep_merge(DEFAULTS["layout"], user_data["layout"])
            if isinstance(user_data.get("ascii_art"), dict):
                data["ascii_art"] = deep_merge(
                    DEFAULTS["ascii_art"], user_data["ascii_art"]
                )
    return data


def save_config(path: Path, config: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")


def current_system_theme() -> str:
    result = subprocess.run(
        ["defaults", "read", "-g", "AppleInterfaceStyle"],
        capture_output=True,
        text=True,
    )
    return (
        "dark"
        if result.returncode == 0 and result.stdout.strip() == "Dark"
        else "light"
    )


def parse_display_resolutions(system_profiler_output: str) -> list[tuple[int, int]]:
    resolutions = []
    for line in system_profiler_output.splitlines():
        match = re.search(r"\bResolution:\s*(\d+)\s*x\s*(\d+)\b", line)
        if match:
            resolutions.append((int(match.group(1)), int(match.group(2))))
    return resolutions


def detected_wallpaper_size() -> tuple[int, int]:
    result = subprocess.run(
        ["system_profiler", "SPDisplaysDataType"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return FALLBACK_WALLPAPER_SIZE
    resolutions = parse_display_resolutions(result.stdout)
    if not resolutions:
        return FALLBACK_WALLPAPER_SIZE
    return max(resolutions, key=lambda size: size[0] * size[1])


def wallpaper_size(config: dict) -> tuple[int, int]:
    width = config.get("width")
    height = config.get("height")
    if width not in {None, "auto"} and height not in {None, "auto"}:
        return int(width), int(height)
    return detected_wallpaper_size()


def theme_label(config: dict, appearance: str | None = None) -> str:
    theme_name = str(config.get("theme", DEFAULTS["theme"])).lower()
    if theme_name == "system":
        appearance = appearance or current_system_theme()
        return f"system -> {appearance}"
    return theme_name


def theme_for(config: dict, appearance: str | None = None) -> dict:
    theme_name = str(config.get("theme", DEFAULTS["theme"])).lower()
    if theme_name == "system":
        theme_name = appearance or current_system_theme()
    themes = config.get("themes", {})
    if theme_name not in themes:
        valid = ", ".join(["system", *sorted(themes)])
        raise SystemExit(f"Unknown theme {theme_name!r}. Expected one of: {valid}")
    return themes[theme_name]


def expand_user_path(value: str) -> Path:
    return Path(value).expanduser()


def ascii_path_for(config: dict) -> Path:
    path = config.get("ascii_art", {}).get("file", str(DEFAULT_ASCII))
    return expand_user_path(str(path))


def ensure_files(config_path: Path, todos_path: Path) -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    todos_path.parent.mkdir(parents=True, exist_ok=True)
    if not config_path.exists():
        save_config(config_path, load_config(config_path))
    if not todos_path.exists():
        todos_path.write_text(
            "Ship the important thing\nReply to the one email\nTake a real break\n",
            encoding="utf-8",
        )
    config = load_config(config_path)
    ascii_path = ascii_path_for(config)
    ascii_path.parent.mkdir(parents=True, exist_ok=True)
    if not ascii_path.exists():
        ascii_path.write_text("", encoding="utf-8")


def parse_todos(path: Path) -> list[Todo]:
    if not path.exists():
        return []
    todos: list[Todo] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        done = False
        match = re.match(r"^\[( |x|X)\]\s*(.+)$", line)
        if match:
            done = match.group(1).lower() == "x"
            line = match.group(2).strip()
        todos.append(Todo(text=line, done=done))
    return todos


def write_todos(path: Path, todos: Iterable[Todo]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"[{'x' if todo.done else ' '}] {todo.text}" for todo in todos]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def parse_color(value: str) -> tuple[int, int, int]:
    value = value.strip().lstrip("#")
    if len(value) != 6:
        raise ValueError(f"Expected #RRGGBB color, got {value!r}")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))


def font(path: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default(size=size)


FontCandidate = tuple[str, ImageFont.FreeTypeFont | ImageFont.ImageFont]


def load_font_candidates(paths: Iterable[str], size: int) -> list[FontCandidate]:
    fonts = []
    for path in paths:
        expanded = expand_user_path(str(path))
        if expanded.exists():
            fonts.append((str(expanded), font(str(expanded), size)))
    return fonts


def text_width(
    draw: ImageDraw.ImageDraw, text: str, selected_font: ImageFont.ImageFont
) -> int:
    bbox = draw.textbbox((0, 0), text, font=selected_font)
    return bbox[2] - bbox[0]


def unicode_block(char: str) -> str:
    codepoint = ord(char)
    if 0x2800 <= codepoint <= 0x28FF:
        return "braille"
    if 0x2500 <= codepoint <= 0x259F:
        return "box"
    if 0x25A0 <= codepoint <= 0x25FF:
        return "geometric"
    if 0x2190 <= codepoint <= 0x21FF:
        return "arrow"
    if 0x2600 <= codepoint <= 0x27BF:
        return "symbol"
    return "text"


def terminal_columns(char: str) -> int:
    if not char or unicodedata.combining(char):
        return 0
    if unicodedata.east_asian_width(char) in {"F", "W"}:
        return 2
    return 1


class AsciiArtRenderer:
    def __init__(
        self,
        draw: ImageDraw.ImageDraw,
        primary_font: ImageFont.ImageFont,
        fallback_fonts: list[FontCandidate],
        fill: tuple[int, int, int],
        cell_width: int,
        line_height: int,
        line_gap: int,
        letter_spacing: int,
        tab_width: int,
    ) -> None:
        self.draw = draw
        self.primary_font = primary_font
        self.fallback_fonts = fallback_fonts
        self.fill = fill
        self.cell_width = cell_width
        self.line_height = line_height
        self.line_gap = line_gap
        self.letter_spacing = letter_spacing
        self.tab_width = tab_width
        self._font_cache: dict[str, ImageFont.ImageFont] = {}

    def font_for(self, char: str) -> ImageFont.ImageFont:
        if char in self._font_cache:
            return self._font_cache[char]
        block = unicode_block(char)
        selected = self.primary_font
        if block != "text" and self.fallback_fonts:
            if block == "braille":
                selected = next(
                    (
                        candidate
                        for path, candidate in self.fallback_fonts
                        if "braille" in path.lower()
                    ),
                    self.fallback_fonts[0][1],
                )
            else:
                selected = next(
                    (
                        candidate
                        for path, candidate in self.fallback_fonts
                        if "braille" not in path.lower()
                    ),
                    self.fallback_fonts[0][1],
                )
        self._font_cache[char] = selected
        return selected

    def expand_tabs(self, line: str) -> str:
        result: list[str] = []
        column = 0
        for char in line:
            if char == "\t":
                spaces = self.tab_width - (column % self.tab_width)
                result.append(" " * spaces)
                column += spaces
                continue
            result.append(char)
            column += terminal_columns(char)
        return "".join(result)

    def line_columns(self, line: str) -> int:
        return sum(terminal_columns(char) for char in self.expand_tabs(line))

    def cell_to_x(self, start_x: int, column: int) -> int:
        return start_x + (column * (self.cell_width + self.letter_spacing))

    def line_width(self, line: str) -> int:
        columns = self.line_columns(line)
        if columns <= 0:
            return 0
        return (columns * self.cell_width) + ((columns - 1) * self.letter_spacing)

    def block_size(self, lines: list[str]) -> tuple[int, int]:
        block_width = max((self.line_width(line) for line in lines), default=0)
        block_height = (len(lines) * self.line_height) + (
            max(0, len(lines) - 1) * self.line_gap
        )
        return block_width, block_height

    def draw_line(self, x: int, y: int, line: str) -> None:
        column = 0
        for char in self.expand_tabs(line):
            columns = terminal_columns(char)
            if char != " " and columns > 0:
                self.draw.text(
                    (self.cell_to_x(x, column), y),
                    char,
                    fill=self.fill,
                    font=self.font_for(char),
                )
            column += columns

    def draw_block(
        self, x: int, y: int, lines: list[str], block_width: int, align: str
    ) -> None:
        current_y = y
        for line in lines:
            line_width = self.line_width(line)
            if align == "left":
                line_x = x
            elif align == "center":
                line_x = x + ((block_width - line_width) // 2)
            else:
                line_x = x + (block_width - line_width)
            self.draw_line(line_x, current_y, line)
            current_y += self.line_height + self.line_gap


def wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    selected_font: ImageFont.ImageFont,
    max_width: int,
) -> list[str]:
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if text_width(draw, candidate, selected_font) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def color_from_theme(theme: dict, key: str) -> tuple[int, int, int]:
    if key.startswith("#"):
        return parse_color(key)
    if key not in theme:
        valid = ", ".join(sorted(theme))
        raise ValueError(
            f"Unknown theme color {key!r}. Expected one of: {valid}, or #RRGGBB"
        )
    return parse_color(theme[key])


def load_ascii_text(config: dict) -> str:
    art = config.get("ascii_art", {})
    art_file = ascii_path_for(config)
    if art_file.exists():
        return art_file.read_text(encoding="utf-8").rstrip("\n")
    return str(art.get("text", "")).rstrip("\n")


def build_ascii_renderer(
    draw: ImageDraw.ImageDraw,
    config: dict,
    theme: dict,
) -> tuple[AsciiArtRenderer, list[str], int, int] | None:
    art = config.get("ascii_art", {})
    if not art.get("enabled"):
        return None
    text = load_ascii_text(config)
    if not text:
        return None

    art_font_path = expand_user_path(str(art.get("font", config["font"])))
    selected_font = font(
        str(art_font_path), int(art.get("font_size", config["font_size"]))
    )
    fallback_fonts = load_font_candidates(
        art.get("font_fallbacks", []), int(art.get("font_size", config["font_size"]))
    )
    fill = color_from_theme(theme, str(art.get("color", "muted")))
    lines = text.splitlines()
    if not lines:
        return

    line_gap = int(
        art.get(
            "line_gap", max(6, int(art.get("font_size", config["font_size"]) * 0.18))
        )
    )
    letter_spacing = int(art.get("letter_spacing", 0))
    configured_cell_width = art.get("cell_width", "auto")
    if configured_cell_width == "auto":
        cell_width = max(
            text_width(draw, " ", selected_font),
            text_width(draw, "0", selected_font),
            text_width(draw, "M", selected_font),
        )
    else:
        cell_width = int(configured_cell_width)
    configured_line_height = art.get("line_height", "auto")
    if configured_line_height == "auto":
        sample = "Mg|_\\/{}``;"
        bbox = draw.textbbox((0, 0), sample, font=selected_font)
        line_height = bbox[3] - bbox[1]
    else:
        line_height = int(configured_line_height)

    renderer = AsciiArtRenderer(
        draw=draw,
        primary_font=selected_font,
        fallback_fonts=fallback_fonts,
        fill=fill,
        cell_width=cell_width,
        line_height=line_height,
        line_gap=line_gap,
        letter_spacing=letter_spacing,
        tab_width=int(art.get("tab_width", 4)),
    )
    block_width, block_height = renderer.block_size(lines)
    return renderer, lines, block_width, block_height


def draw_ascii_block(
    ascii_block: tuple[AsciiArtRenderer, list[str], int, int] | None,
    x: int,
    y: int,
    align: str,
) -> None:
    if ascii_block is None:
        return
    renderer, lines, block_width, _ = ascii_block
    renderer.draw_block(x, y, lines, block_width, align)


def task_block_height(
    draw: ImageDraw.ImageDraw,
    config: dict,
    todos: list[Todo],
    title_font: ImageFont.ImageFont,
    item_font: ImageFont.ImageFont,
    max_text_width: int,
) -> int:
    y = 0
    title_bbox = draw.textbbox((0, y), str(config["title"]), font=title_font)
    y = title_bbox[3] + 95
    if not todos:
        bbox = draw.textbbox((0, y), "No todos.", font=item_font)
        return bbox[3]
    for todo in todos:
        lines = wrap_text(draw, todo.text, item_font, max_text_width)
        line_y = y
        for line in lines:
            bbox = draw.textbbox((0, line_y), line, font=item_font)
            line_y = bbox[3] + 10
        y = line_y + int(config["line_gap"])
    return y


def draw_task_block(
    draw: ImageDraw.ImageDraw,
    config: dict,
    todos: list[Todo],
    title_font: ImageFont.ImageFont,
    item_font: ImageFont.ImageFont,
    x: int,
    y: int,
    block_width: int,
    fg: tuple[int, int, int],
    muted: tuple[int, int, int],
    accent: tuple[int, int, int],
) -> None:
    max_text_width = block_width - 95
    draw.text((x, y), str(config["title"]), fill=fg, font=title_font)
    title_bbox = draw.textbbox((x, y), str(config["title"]), font=title_font)
    y = title_bbox[3] + 95

    if not todos:
        draw.text((x, y), "No todos.", fill=muted, font=item_font)
        return

    for todo in todos:
        box_size = int(config["font_size"] * 0.46)
        box_x = x + 8
        box_y = y + int(config["font_size"] * 0.28)
        color = muted if todo.done else fg

        draw.rounded_rectangle(
            (box_x, box_y, box_x + box_size, box_y + box_size),
            radius=4,
            outline=accent if not todo.done else muted,
            width=4,
        )
        if todo.done:
            draw.line(
                (
                    box_x + 6,
                    box_y + box_size // 2,
                    box_x + box_size // 2,
                    box_y + box_size - 7,
                    box_x + box_size - 5,
                    box_y + 7,
                ),
                fill=muted,
                width=5,
                joint="curve",
            )

        lines = wrap_text(draw, todo.text, item_font, max_text_width)
        text_x = x + 82
        line_y = y
        for line in lines:
            draw.text((text_x, line_y), line, fill=color, font=item_font)
            bbox = draw.textbbox((text_x, line_y), line, font=item_font)
            if todo.done:
                strike_y = (bbox[1] + bbox[3]) // 2
                draw.line((text_x, strike_y, bbox[2], strike_y), fill=muted, width=3)
            line_y = bbox[3] + 10
        y = line_y + int(config["line_gap"])


def vertical_position(
    config: dict, height: int, block_height: int, section: dict | None = None
) -> int:
    section = section or {}
    vertical = str(section.get("vertical", "top")).lower()
    padding = int(config["padding"])
    if vertical == "top":
        return int(section.get("top", padding))
    if vertical == "bottom":
        return height - int(section.get("bottom", padding)) - block_height
    if vertical == "center":
        return (height - block_height) // 2
    return padding


def horizontal_padding(
    config: dict, section: dict | None = None, side: str = "left"
) -> int:
    section = section or {}
    if "padding" in section:
        return int(section["padding"])
    key = f"{side}_padding"
    if key in section:
        return int(section[key])
    return int(config["padding"])


def ascii_padding(config: dict) -> int:
    return int(config.get("ascii_art", {}).get("padding", config["padding"]))


def filter_seed(config: dict, filter_config: dict) -> int:
    return int(filter_config.get("seed", config.get("filter_seed", 1337)))


def apply_grain(image: Image.Image, config: dict, filter_config: dict) -> Image.Image:
    amount = float(filter_config.get("amount", 0.08))
    strength = int(filter_config.get("strength", 18))
    blur = float(filter_config.get("blur", 0))
    rng = random.Random(filter_seed(config, filter_config))
    width, height = image.size
    data = [128 + rng.randint(-strength, strength) for _ in range(width * height)]
    noise = Image.new("L", image.size)
    noise.putdata(data)
    noise_rgb = Image.merge("RGB", (noise, noise, noise))
    if blur > 0:
        noise_rgb = noise_rgb.filter(ImageFilter.GaussianBlur(blur))
    return Image.blend(image, ImageChops.overlay(image, noise_rgb), amount)


def filter_color(
    theme: dict, filter_config: dict, default: str = "foreground"
) -> tuple[int, int, int]:
    color = filter_config.get("color", default)
    if isinstance(color, str):
        return color_from_theme(theme, color)
    return tuple(color)


def apply_canvas_weave(
    image: Image.Image, config: dict, theme: dict, filter_config: dict
) -> Image.Image:
    spacing = int(filter_config.get("spacing", 8))
    opacity = int(filter_config.get("opacity", 10))
    line_width = int(filter_config.get("width", 1))
    color = filter_color(theme, filter_config)
    img = image.copy()
    draw = ImageDraw.Draw(img, "RGBA")
    width, height = img.size
    for x in range(0, width, spacing):
        alpha = opacity if (x // spacing) % 2 else max(1, opacity // 2)
        draw.line((x, 0, x, height), fill=(*color, alpha), width=line_width)
    for y in range(0, height, spacing):
        alpha = opacity if (y // spacing) % 2 else max(1, opacity // 2)
        draw.line((0, y, width, y), fill=(*color, alpha), width=line_width)
    return img


def apply_subtle_grid(
    image: Image.Image, config: dict, theme: dict, filter_config: dict
) -> Image.Image:
    spacing = int(filter_config.get("spacing", 64))
    opacity = int(filter_config.get("opacity", 12))
    color = filter_color(theme, filter_config)
    img = image.copy()
    draw = ImageDraw.Draw(img, "RGBA")
    width, height = img.size
    for x in range(0, width, spacing):
        draw.line((x, 0, x, height), fill=(*color, opacity), width=1)
    for y in range(0, height, spacing):
        draw.line((0, y, width, y), fill=(*color, opacity), width=1)
    return img


def apply_bloom(image: Image.Image, config: dict, filter_config: dict) -> Image.Image:
    radius = float(filter_config.get("radius", 10))
    amount = float(filter_config.get("amount", 0.14))
    threshold = int(filter_config.get("threshold", 180))
    gray = image.convert("L")
    mask = gray.point(
        lambda value: max(0, value - threshold) * 255 // max(1, 255 - threshold)
    )
    glow = Image.composite(image, Image.new("RGB", image.size, (0, 0, 0)), mask)
    glow = glow.filter(ImageFilter.GaussianBlur(radius))
    return Image.blend(image, ImageChops.screen(image, glow), amount)


def apply_filters(image: Image.Image, config: dict, theme: dict) -> Image.Image:
    filtered = image
    for filter_config in config.get("filters", []):
        if not filter_config.get("enabled", True):
            continue
        filter_type = str(filter_config.get("type", "")).lower()
        if filter_type == "grain":
            filtered = apply_grain(filtered, config, filter_config)
        elif filter_type == "canvas_weave":
            filtered = apply_canvas_weave(filtered, config, theme, filter_config)
        elif filter_type == "subtle_grid":
            filtered = apply_subtle_grid(filtered, config, theme, filter_config)
        elif filter_type == "bloom":
            filtered = apply_bloom(filtered, config, filter_config)
        else:
            raise ValueError(f"Unknown filter type: {filter_type}")
    return filtered


def render(
    config_path: Path,
    todos_path: Path,
    output_path: Path,
    appearance: str | None = None,
) -> Path:
    ensure_files(config_path, todos_path)
    config = load_config(config_path)
    todos = parse_todos(todos_path)[: int(config["max_items"])]

    width, height = wallpaper_size(config)
    theme = theme_for(config, appearance)
    bg = parse_color(theme["background"])
    fg = parse_color(theme["foreground"])
    muted = parse_color(theme["muted"])
    accent = parse_color(theme["accent"])

    image = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(image)
    title_font = font(str(config["title_font"]), int(config["title_size"]))
    item_font = font(str(config["font"]), int(config["font_size"]))

    padding = int(config["padding"])
    layout = config.get("layout", {})
    mode = str(layout.get("mode", "tasks_left_ascii_right")).lower()
    gap = int(layout.get("gap", 180))
    configured_tasks_width = int(
        layout.get("tasks_width", min(1300, width - (padding * 2)))
    )
    ascii_block = build_ascii_renderer(draw, config, theme)
    ascii_width = ascii_block[2] if ascii_block else 0
    ascii_height = ascii_block[3] if ascii_block else 0
    ascii_config = config.get("ascii_art", {})
    task_config = layout.get("tasks", {"vertical": "top"})
    left_edge = horizontal_padding(config, layout, "left")
    right_edge = width - horizontal_padding(config, layout, "right")

    if mode == "tasks_center" or not ascii_block:
        task_width = min(configured_tasks_width, right_edge - left_edge)
        task_x = left_edge + ((right_edge - left_edge - task_width) // 2)
        task_y = vertical_position(
            config,
            height,
            task_block_height(
                draw, config, todos, title_font, item_font, max(1, task_width - 95)
            ),
            task_config,
        )
    elif mode == "ascii_left_tasks_right":
        ascii_x = ascii_padding(config)
        ascii_y = vertical_position(config, height, ascii_height, ascii_config)
        draw_ascii_block(
            ascii_block,
            ascii_x,
            ascii_y,
            str(ascii_config.get("align", "right")).lower(),
        )
        task_right = right_edge
        available_task_width = max(320, task_right - (ascii_x + ascii_width + gap))
        task_width = min(configured_tasks_width, available_task_width)
        task_x = task_right - task_width
        task_y = vertical_position(
            config,
            height,
            task_block_height(
                draw, config, todos, title_font, item_font, max(1, task_width - 95)
            ),
            task_config,
        )
    else:
        ascii_right = width - ascii_padding(config)
        ascii_x = ascii_right - ascii_width
        ascii_y = vertical_position(config, height, ascii_height, ascii_config)
        draw_ascii_block(
            ascii_block,
            ascii_x,
            ascii_y,
            str(ascii_config.get("align", "right")).lower(),
        )
        task_x = left_edge
        available_task_width = max(320, ascii_x - gap - task_x)
        task_width = min(configured_tasks_width, available_task_width)
        task_y = vertical_position(
            config,
            height,
            task_block_height(
                draw, config, todos, title_font, item_font, max(1, task_width - 95)
            ),
            task_config,
        )

    draw_task_block(
        draw,
        config,
        todos,
        title_font,
        item_font,
        task_x,
        task_y,
        task_width,
        fg,
        muted,
        accent,
    )

    image = apply_filters(image, config, theme)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(output_path)
    return output_path


def cache_busted_wallpaper(image_path: Path) -> Path:
    APPLIED_DIR.mkdir(parents=True, exist_ok=True)
    unique_path = APPLIED_DIR / f"wallpaper-{time.time_ns()}.png"
    shutil.copy2(image_path, unique_path)
    applied = sorted(
        APPLIED_DIR.glob("wallpaper-*.png"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for old_path in applied[8:]:
        old_path.unlink(missing_ok=True)
    return unique_path


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def set_wallpaper(image_path: Path) -> Path:
    applied_path = cache_busted_wallpaper(image_path)
    script = (
        'tell application "System Events"\n'
        f'  set picture of every desktop to POSIX file "{applied_path}"\n'
        "end tell"
    )
    subprocess.run(["osascript", "-e", script], check=True)
    return applied_path


def edit_file(path: Path) -> None:
    editor = os.environ.get("EDITOR", "open -e")
    subprocess.run([*shlex.split(editor), str(path)], check=True)


def edit_file_blocking(path: Path) -> None:
    editor = os.environ.get("EDITOR")
    if editor:
        subprocess.run([*shlex.split(editor), str(path)], check=True)
    elif shutil.which("nano"):
        subprocess.run(["nano", str(path)], check=True)
    else:
        subprocess.run(["open", "-W", "-e", str(path)], check=True)


def install_agent(
    script_path: Path, config_path: Path, todos_path: Path, output_path: Path
) -> None:
    python = Path(sys.executable)
    LAUNCH_AGENT.parent.mkdir(parents=True, exist_ok=True)
    plist = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.minwall.watch</string>
  <key>ProgramArguments</key>
  <array>
    <string>{python}</string>
    <string>{script_path}</string>
    <string>--config</string>
    <string>{config_path}</string>
    <string>--todos</string>
    <string>{todos_path}</string>
    <string>--output</string>
    <string>{output_path}</string>
    <string>watch</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>{APP_DIR / "watch.log"}</string>
  <key>StandardErrorPath</key>
  <string>{APP_DIR / "watch.err.log"}</string>
</dict>
</plist>
"""
    LAUNCH_AGENT.write_text(plist, encoding="utf-8")
    subprocess.run(
        ["launchctl", "unload", str(LAUNCH_AGENT)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    subprocess.run(["launchctl", "load", str(LAUNCH_AGENT)], check=True)


def uninstall_agent() -> None:
    if LAUNCH_AGENT.exists():
        subprocess.run(
            ["launchctl", "unload", str(LAUNCH_AGENT)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        LAUNCH_AGENT.unlink()


def watched_paths(config_path: Path, todos_path: Path, config: dict) -> list[Path]:
    return [config_path, todos_path, ascii_path_for(config)]


def changed_paths(paths: Iterable[Path], previous: dict[Path, int]) -> list[Path]:
    changed = []
    for path in paths:
        mtime = path.stat().st_mtime_ns if path.exists() else 0
        if previous.get(path) != mtime:
            previous[path] = mtime
            changed.append(path)
    return changed


def maybe_changed(paths: Iterable[Path], previous: dict[Path, int]) -> bool:
    return bool(changed_paths(paths, previous))


def uses_system_theme(config: dict) -> bool:
    return str(config.get("theme", DEFAULTS["theme"])).lower() == "system"


def watch_log(message: str) -> None:
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{timestamp}] {message}", flush=True)


def command_render(args: argparse.Namespace) -> None:
    output = render(args.config, args.todos, args.output)
    if args.set:
        output = set_wallpaper(output)
    print(output)


def command_add(args: argparse.Namespace) -> None:
    ensure_files(args.config, args.todos)
    todos = parse_todos(args.todos)
    todos.append(Todo(args.text, done=False))
    write_todos(args.todos, todos)
    output = render(args.config, args.todos, args.output)
    set_wallpaper(output)
    print(f"Added: {args.text}")


def command_done(args: argparse.Namespace) -> None:
    ensure_files(args.config, args.todos)
    todos = parse_todos(args.todos)
    index = args.index - 1
    if index < 0 or index >= len(todos):
        raise SystemExit(f"No todo at index {args.index}")
    todos[index].done = True
    write_todos(args.todos, todos)
    output = render(args.config, args.todos, args.output)
    set_wallpaper(output)
    print(f"Done: {todos[index].text}")


def command_list(args: argparse.Namespace) -> None:
    ensure_files(args.config, args.todos)
    for index, todo in enumerate(parse_todos(args.todos), start=1):
        marker = "x" if todo.done else " "
        print(f"{index:2}. [{marker}] {todo.text}")


def command_theme(args: argparse.Namespace) -> None:
    ensure_files(args.config, args.todos)
    config = load_config(args.config)
    themes = config.get("themes", {})
    if args.name is None:
        resolved = theme_for(config)
        print(f"Current: {theme_label(config)} ({resolved['name']})")
        return
    if args.name != "system" and args.name not in themes:
        valid = ", ".join(["system", *sorted(themes)])
        raise SystemExit(f"Unknown theme {args.name!r}. Expected one of: {valid}")
    config["theme"] = args.name
    save_config(args.config, config)
    output = render(args.config, args.todos, args.output)
    applied = set_wallpaper(output)
    print(f"Theme: {theme_label(config)} ({theme_for(config)['name']})")
    print(f"Applied: {applied}")


def current_wallpaper() -> str:
    result = subprocess.run(
        [
            "osascript",
            "-e",
            'tell application "System Events" to get picture of every desktop',
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def command_status(args: argparse.Namespace) -> None:
    ensure_files(args.config, args.todos)
    config = load_config(args.config)
    theme = theme_for(config)
    output = render(args.config, args.todos, args.output)
    with Image.open(output) as image:
        bg_pixel = "#%02X%02X%02X" % image.getpixel((0, 0))
        rendered_size = f"{image.width}x{image.height}"
    print(f"Theme: {theme_label(config)} ({theme['name']})")
    print(f"macOS appearance: {current_system_theme()}")
    print(f"Theme background: {theme['background']}")
    print(f"Rendered background: {bg_pixel}")
    print(f"Rendered size: {rendered_size}")
    print(f"Rendered file: {output}")
    print(f"ASCII file: {ascii_path_for(config)}")
    print(f"macOS wallpaper: {current_wallpaper()}")


def command_edit(args: argparse.Namespace) -> None:
    ensure_files(args.config, args.todos)
    edit_file(args.todos)


def command_config(args: argparse.Namespace) -> None:
    ensure_files(args.config, args.todos)
    edit_file(args.config)


def command_install_agent(args: argparse.Namespace) -> None:
    ensure_files(args.config, args.todos)
    config = load_config(args.config)
    config["theme"] = "system"
    save_config(args.config, config)
    apply_wallpaper(args.config, args.todos, args.output)
    install_agent(Path(__file__).resolve(), args.config, args.todos, args.output)
    print(f"Installed watcher: {LAUNCH_AGENT}")
    print("Theme: system")


def command_uninstall_agent(args: argparse.Namespace) -> None:
    uninstall_agent()
    print(f"Removed watcher: {LAUNCH_AGENT}")


def command_watch(args: argparse.Namespace) -> None:
    previous: dict[Path, int] = {}
    previous_appearance: str | None = None
    previous_render_digest: str | None = None
    watch_log(f"Watcher started. Poll interval: {args.interval:g}s")
    while True:
        config = load_config(args.config)
        appearance = None
        reasons = [
            str(path)
            for path in changed_paths(watched_paths(args.config, args.todos, config), previous)
        ]
        if uses_system_theme(config):
            appearance = current_system_theme()
            if previous_appearance != appearance:
                previous_appearance = appearance
                reasons.append(f"macOS appearance: {appearance}")
        else:
            previous_appearance = None
        if reasons:
            reason_text = ", ".join(str(path) for path in reasons)
            output = render(args.config, args.todos, args.output, appearance)
            render_digest = file_digest(output)
            if previous_render_digest == render_digest:
                watch_log(
                    f"Skipped apply; rendered image unchanged after: {reason_text}"
                )
            else:
                applied = set_wallpaper(output)
                previous_render_digest = render_digest
                watch_log(f"Applied {applied} after: {reason_text}")
        time.sleep(args.interval)


def apply_wallpaper(config_path: Path, todos_path: Path, output_path: Path) -> Path:
    output = render(config_path, todos_path, output_path)
    return set_wallpaper(output)


def read_key() -> str:
    fd = sys.stdin.fileno()
    previous = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        char = sys.stdin.read(1)
        if char == "\x1b":
            char += sys.stdin.read(2)
        return char
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, previous)


def erase_lines(count: int) -> None:
    if count <= 0:
        return
    sys.stdout.write(f"\033[{count}A")
    for _ in range(count):
        sys.stdout.write("\r\033[2K\033[1B")
    sys.stdout.write(f"\033[{count}A")
    sys.stdout.flush()


def write_tui(lines: list[str], previous_count: int) -> int:
    erase_lines(previous_count)
    sys.stdout.write("\n".join(lines) + "\n")
    sys.stdout.flush()
    return len(lines)


def prompt_below(block_lines: int, prompt: str) -> tuple[int, str]:
    erase_lines(block_lines)
    return 1, input(prompt)


def prompt_prefilled_below(block_lines: int, prompt: str, default: str) -> tuple[int, str]:
    erase_lines(block_lines)
    fd = sys.stdin.fileno()
    previous = termios.tcgetattr(fd)
    buffer = list(default)
    cursor = len(buffer)

    def redraw() -> None:
        text = "".join(buffer)
        sys.stdout.write("\r\033[2K" + prompt + text)
        if len(buffer) > cursor:
            sys.stdout.write(f"\033[{len(buffer) - cursor}D")
        sys.stdout.flush()

    sys.stdout.write(prompt + default)
    sys.stdout.flush()
    try:
        tty.setraw(fd)
        while True:
            char = sys.stdin.read(1)
            if char in {"\r", "\n"}:
                sys.stdout.write("\n")
                sys.stdout.flush()
                return 1, "".join(buffer)
            if char == "\x03":
                raise KeyboardInterrupt
            if char == "\x1b":
                sequence = sys.stdin.read(2)
                if sequence == "[D" and cursor > 0:
                    cursor -= 1
                    sys.stdout.write("\033[1D")
                    sys.stdout.flush()
                elif sequence == "[C" and cursor < len(buffer):
                    cursor += 1
                    sys.stdout.write("\033[1C")
                    sys.stdout.flush()
                continue
            if char in {"\x7f", "\b"}:
                if cursor > 0:
                    del buffer[cursor - 1]
                    cursor -= 1
                    redraw()
                continue
            if char == "\x01":
                cursor = 0
                redraw()
                continue
            if char == "\x05":
                cursor = len(buffer)
                redraw()
                continue
            if char == "\x15":
                del buffer[:cursor]
                cursor = 0
                redraw()
                continue
            if char >= " ":
                buffer.insert(cursor, char)
                cursor += 1
                redraw()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, previous)


def truncate_text(text: str, width: int) -> str:
    if len(text) <= width:
        return text
    return text[: max(0, width - 3)] + "..."


def tui_lines(
    config_path: Path,
    todos_path: Path,
    selected: int,
    message: str,
) -> list[str]:
    config = load_config(config_path)
    theme = theme_for(config)
    todos = parse_todos(todos_path)
    lines = [
        f"Theme: {theme_label(config)} ({theme['name']}) | Tasks: {len(todos)}",
        "",
    ]
    if todos:
        for index, todo in enumerate(todos):
            cursor = ">" if index == selected else " "
            marker = "x" if todo.done else " "
            line = f"{cursor} [{marker}] {truncate_text(todo.text, 92)}"
            if index == selected:
                line = f"\033[7m{line}\033[0m"
            lines.append(line)
    else:
        lines.append("> No tasks. Press a to add one.")
    lines.extend(
        [
            "",
            "Up/Down move  Enter toggle  a add  e edit task  x delete  E edit file  t theme  r apply  , settings  q quit",
        ]
    )
    if message:
        lines.append(message)
    return lines


def settings_lines(selected: int, message: str) -> list[str]:
    items = settings_items()
    lines = ["minwall settings", ""]
    for index, (label, _) in enumerate(items):
        cursor = ">" if index == selected else " "
        line = f"{cursor} {label}"
        if index == selected:
            line = f"\033[7m{line}\033[0m"
        lines.append(line)
    lines.extend(["", "Up/Down move  Enter select  Esc/, back  q quit"])
    if message:
        lines.append(message)
    return lines


def settings_items() -> list[tuple[str, str]]:
    return [
        ("Status", "status"),
        ("Edit config", "config"),
        ("Install auto-update watcher", "install_watcher"),
        ("Remove auto-update watcher", "remove_watcher"),
    ]


def watcher_installed() -> bool:
    return LAUNCH_AGENT.exists()


def short_status(config_path: Path, todos_path: Path, output_path: Path) -> str:
    config = load_config(config_path)
    theme = theme_for(config)
    output = render(config_path, todos_path, output_path)
    with Image.open(output) as image:
        bg_pixel = "#%02X%02X%02X" % image.getpixel((0, 0))
    watcher = "installed" if watcher_installed() else "not installed"
    return f"{theme_label(config)} ({theme['name']}), bg {bg_pixel}, watcher {watcher}"


def run_settings_action(
    action: str,
    config_path: Path,
    todos_path: Path,
    output_path: Path,
) -> str:
    if action == "status":
        return short_status(config_path, todos_path, output_path)
    if action == "config":
        edit_file_blocking(config_path)
        apply_wallpaper(config_path, todos_path, output_path)
        return "Config edited and applied."
    if action == "install_watcher":
        config = load_config(config_path)
        config["theme"] = "system"
        save_config(config_path, config)
        apply_wallpaper(config_path, todos_path, output_path)
        install_agent(Path(__file__).resolve(), config_path, todos_path, output_path)
        return "Auto-update watcher installed. Theme: system."
    if action == "remove_watcher":
        uninstall_agent()
        return "Auto-update watcher removed."
    return "Unknown settings action."


def clamp_selected(selected: int, todos_path: Path) -> int:
    todos = parse_todos(todos_path)
    if not todos:
        return 0
    return max(0, min(selected, len(todos) - 1))


def toggle_selected_task(
    config_path: Path, todos_path: Path, output_path: Path, selected: int
) -> str:
    todos = parse_todos(todos_path)
    if not todos:
        return "No task selected."
    todos[selected].done = not todos[selected].done
    write_todos(todos_path, todos)
    apply_wallpaper(config_path, todos_path, output_path)
    state = "done" if todos[selected].done else "open"
    return f"Marked {state}: {todos[selected].text}"


def delete_selected_task(
    config_path: Path, todos_path: Path, output_path: Path, selected: int
) -> str:
    todos = parse_todos(todos_path)
    if not todos:
        return "No task selected."
    removed = todos.pop(selected)
    write_todos(todos_path, todos)
    apply_wallpaper(config_path, todos_path, output_path)
    return f"Deleted: {removed.text}"


def edit_selected_task(
    config_path: Path,
    todos_path: Path,
    output_path: Path,
    selected: int,
    text: str,
) -> str:
    todos = parse_todos(todos_path)
    if not todos:
        return "No task selected."
    new_text = text.strip()
    if not new_text:
        return "No task changed."
    old_text = todos[selected].text
    todos[selected].text = new_text
    write_todos(todos_path, todos)
    apply_wallpaper(config_path, todos_path, output_path)
    if old_text == new_text:
        return f"Unchanged: {new_text}"
    return f"Edited: {new_text}"


def toggle_theme(config_path: Path, todos_path: Path, output_path: Path) -> str:
    config = load_config(config_path)
    current = str(config.get("theme", DEFAULTS["theme"])).lower()
    order = ["system", "light", "dark"]
    next_theme = (
        order[(order.index(current) + 1) % len(order)] if current in order else "system"
    )
    config["theme"] = next_theme
    save_config(config_path, config)
    apply_wallpaper(config_path, todos_path, output_path)
    return f"Theme: {theme_label(config)} ({theme_for(config)['name']})"


def interactive_menu(
    config_path: Path = DEFAULT_CONFIG,
    todos_path: Path = DEFAULT_TODOS,
    output_path: Path = DEFAULT_OUTPUT,
) -> None:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise SystemExit(
            "Interactive mode needs a real terminal. Use a subcommand for scripts."
        )
    ensure_files(config_path, todos_path)
    selected = 0
    settings_selected = 0
    mode = "tasks"
    previous_count = 0
    message = ""

    try:
        while True:
            if mode == "settings":
                settings_selected = max(
                    0, min(settings_selected, len(settings_items()) - 1)
                )
                previous_count = write_tui(
                    settings_lines(settings_selected, message), previous_count
                )
            else:
                selected = clamp_selected(selected, todos_path)
                previous_count = write_tui(
                    tui_lines(config_path, todos_path, selected, message),
                    previous_count,
                )
            message = ""
            key = read_key()
            todos = parse_todos(todos_path)
            if key in {"q", "\x03"}:
                erase_lines(previous_count)
                return
            if mode == "settings":
                items = settings_items()
                if key in {"\x1b", ",", "h"}:
                    mode = "tasks"
                elif key in {"\x1b[A", "k"}:
                    settings_selected = (settings_selected - 1) % len(items)
                elif key in {"\x1b[B", "j"}:
                    settings_selected = (settings_selected + 1) % len(items)
                elif key in {"\r", "\n", " "}:
                    action = items[settings_selected][1]
                    if action == "config":
                        erase_lines(previous_count)
                        previous_count = 0
                    message = run_settings_action(
                        action, config_path, todos_path, output_path
                    )
                    if action == "config":
                        mode = "tasks"
                else:
                    message = "Unknown key."
                continue
            if key in {"\x1b[A", "k"} and todos:
                selected = (selected - 1) % len(todos)
            elif key in {"\x1b[B", "j"} and todos:
                selected = (selected + 1) % len(todos)
            elif key in {"\r", "\n", " "}:
                message = toggle_selected_task(
                    config_path, todos_path, output_path, selected
                )
            elif key == "x":
                message = delete_selected_task(
                    config_path, todos_path, output_path, selected
                )
            elif key == "a":
                previous_count, text = prompt_below(previous_count, "Task: ")
                text = text.strip()
                if text:
                    todos = parse_todos(todos_path)
                    todos.append(Todo(text, done=False))
                    write_todos(todos_path, todos)
                    selected = len(todos) - 1
                    apply_wallpaper(config_path, todos_path, output_path)
                    message = f"Added: {text}"
                else:
                    message = "No task added."
            elif key == "e":
                if todos:
                    previous_count, text = prompt_prefilled_below(
                        previous_count, "Edit task: ", todos[selected].text
                    )
                    message = edit_selected_task(
                        config_path, todos_path, output_path, selected, text
                    )
                else:
                    message = "No task selected."
            elif key == "E":
                erase_lines(previous_count)
                previous_count = 0
                edit_file_blocking(todos_path)
                apply_wallpaper(config_path, todos_path, output_path)
                message = "Tasks edited and applied."
            elif key == "t":
                message = toggle_theme(config_path, todos_path, output_path)
            elif key == "r":
                applied = apply_wallpaper(config_path, todos_path, output_path)
                message = f"Applied: {applied}"
            elif key == ",":
                mode = "settings"
            else:
                message = "Unknown key."
    finally:
        sys.stdout.write("\033[?25h")
        sys.stdout.flush()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--todos", type=Path, default=DEFAULT_TODOS)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    sub = parser.add_subparsers(dest="command", required=True)

    render_cmd = sub.add_parser("render", help="Render the wallpaper PNG.")
    render_cmd.add_argument(
        "--set", action="store_true", help="Set the rendered image as the wallpaper."
    )
    render_cmd.set_defaults(func=command_render)

    add_cmd = sub.add_parser("add", help="Append a todo and update the wallpaper.")
    add_cmd.add_argument("text")
    add_cmd.set_defaults(func=command_add)

    done_cmd = sub.add_parser(
        "done", help="Mark a 1-based todo index complete and update the wallpaper."
    )
    done_cmd.add_argument("index", type=int)
    done_cmd.set_defaults(func=command_done)

    list_cmd = sub.add_parser("list", help="List current todos.")
    list_cmd.set_defaults(func=command_list)

    theme_cmd = sub.add_parser("theme", help="Show or switch the color theme.")
    theme_cmd.add_argument("name", nargs="?")
    theme_cmd.set_defaults(func=command_theme)

    status_cmd = sub.add_parser(
        "status", help="Show theme, rendered image, and macOS wallpaper state."
    )
    status_cmd.set_defaults(func=command_status)

    edit_cmd = sub.add_parser(
        "edit", help="Open the todo file in your default text editor."
    )
    edit_cmd.set_defaults(func=command_edit)

    config_cmd = sub.add_parser(
        "config", help="Open the color/layout config in your default text editor."
    )
    config_cmd.set_defaults(func=command_config)

    watch_cmd = sub.add_parser(
        "watch",
        help="Watch config/todos and macOS appearance, then update the wallpaper when they change.",
    )
    watch_cmd.add_argument("--interval", type=float, default=2.0)
    watch_cmd.set_defaults(func=command_watch)

    install_cmd = sub.add_parser(
        "install-agent", help="Start the background watcher at login."
    )
    install_cmd.set_defaults(func=command_install_agent)

    uninstall_cmd = sub.add_parser(
        "uninstall-agent", help="Remove the background watcher."
    )
    uninstall_cmd.set_defaults(func=command_uninstall_agent)

    return parser


def main() -> None:
    if len(sys.argv) == 1:
        interactive_menu()
        return
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
