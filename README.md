# minwall

A tiny macOS dynamic wallpaper tool with a todo list and ASCII art support.

![minwall screenshot](screenshot.jpeg)

## Requirements

- macOS
- Python 3.10+
- pipx

## Install

```sh
brew install pipx
pipx ensurepath
pipx install git+https://github.com/nathanhoulamy/minwall.git
```

Then start minwall:

```sh
minwall
```

Upgrade or uninstall:

```sh
pipx upgrade minwall
pipx uninstall minwall
```

## Quick start

Running it with no arguments opens a small fzf-like terminal UI at the current
cursor position. Use arrow keys to highlight a task, then use single-key
actions:

- `Enter`: check or uncheck the selected task
- `a`: add a task
- `e`: edit the selected task inline
- `x`: delete the selected task
- `E`: edit the todo file
- `t`: cycle system/light/dark theme
- `r`: render and apply the wallpaper
- `,`: open settings
- `q`: quit

Settings contains status, edit config, install watcher, and remove watcher.

You can also use direct commands:

```sh
minwall render --set
```

The first run creates:

- `~/.config/minwall/todos.txt`
- `~/.config/minwall/config.json`
- `~/.config/minwall/wallpaper.png`

When the wallpaper is applied, the tool uses a cache-busted copy under
`~/.config/minwall/applied/` so macOS does not keep showing an older image from
the same file path.

The config file can stay compact. Any omitted settings fall back to minwall's
defaults, so you only need to keep values you actually customize.

## Update todos

```sh
minwall add "Pay rent"
minwall done 1
minwall list
minwall edit
```

Todo lines can be plain text, `[ ] something`, or `[x] done thing`.

## Change theme

```sh
minwall theme system
minwall theme light
minwall theme dark
```

The selected theme and both palettes live in `~/.config/minwall/config.json`.
`system` follows macOS light/dark appearance; `light` and `dark` force a
specific configured palette.

```sh
minwall config
```

Palette shape:

```json
{
  "theme": "system",
  "themes": {
    "light": {
      "name": "Flexoki Light",
      "background": "#FFFCF0",
      "foreground": "#100F0F",
      "muted": "#6F6E69",
      "accent": "#BC5215"
    },
    "dark": {
      "name": "Gruvbox Dark Hard",
      "background": "#1B1D1E",
      "foreground": "#EBDBB2",
      "muted": "#928374",
      "accent": "#FABD2F"
    }
  }
}
```

## Layout

Choose where tasks and ASCII art go with `layout.mode`:

```json
{
  "layout": {
    "mode": "tasks_left_ascii_right",
    "gap": 180,
    "tasks_width": 1300,
    "tasks": {
      "vertical": "top"
    }
  }
}
```

Modes:

- `tasks_left_ascii_right`
- `ascii_left_tasks_right`
- `tasks_center`

`tasks_center` ignores ASCII art and centers the task list.

The wallpaper size is detected from macOS automatically. You only need
`width` and `height` in the config if you want to force a custom render size:

```json
{
  "width": 3024,
  "height": 1964
}
```

Set `layout.tasks.vertical` to `top`, `center`, or `bottom` to place the todo
section vertically. For `top` and `bottom`, optional `top` or `bottom` values
override the global `padding`:

```json
{
  "layout": {
    "tasks": {
      "vertical": "center"
    }
  }
}
```

## ASCII art

Put your art in:

```sh
~/.config/minwall/ascii.txt
```

Then enable it in `~/.config/minwall/config.json`:

```json
{
  "ascii_art": {
    "enabled": true,
    "file": "~/.config/minwall/ascii.txt",
    "font": "~/Library/Fonts/VictorMonoNerdFontMono-Regular.ttf",
    "font_fallbacks": [
      "/System/Library/Fonts/Apple Symbols.ttf",
      "/System/Library/Fonts/Apple Braille.ttf"
    ],
    "font_size": 34,
    "cell_width": "auto",
    "line_height": "auto",
    "tab_width": 4,
    "letter_spacing": 0,
    "line_gap": 6,
    "color": "muted",
    "align": "right",
    "vertical": "center",
    "padding": 220
  }
}
```

The old inline `text` field still works as a fallback if the file is missing,
but using `ascii.txt` is simpler.

`color` can be `foreground`, `muted`, `accent`, `background`, or a hex color
like `#88AAFF`.

Set `ascii_art.vertical` to `top`, `center`, or `bottom` to place the ASCII
section vertically. Like tasks, `top` and `bottom` can use optional `top` or
`bottom` offsets.

For terminal-looking ASCII, use a true mono font for `ascii_art.font`. Good
macOS defaults include `/System/Library/Fonts/SFNSMono.ttf` and
`/System/Library/Fonts/Menlo.ttc`. If the art looks too wide or narrow, adjust
`cell_width` or `letter_spacing`; if rows look too loose or tight, adjust
`line_height` or `line_gap`.

The ASCII renderer always uses terminal-style cells. That is important for art
with spaces, slashes, punctuation, box drawing, block characters, or braille.
Set `cell_width` or `line_height` to a number if `"auto"` does not match your
terminal closely enough. Tabs expand using `tab_width`.

`ascii_art.padding` is the distance from the outer edge where the ASCII block is
placed. In `ascii_left_tasks_right`, it applies from the left edge; in
`tasks_left_ascii_right`, it applies from the right edge.

Braille, box drawing, block, arrow, and symbol characters use the first
available font in `ascii_art.font_fallbacks`, because many mono fonts do not
include those glyphs.

## Filters

Filters run after the wallpaper is rendered. Use one filter or stack several:

```json
{
  "filters": [
    { "type": "canvas_weave", "spacing": 8, "opacity": 8 },
    { "type": "subtle_grid", "spacing": 64, "opacity": 9 },
    { "type": "grain", "amount": 0.14, "strength": 24 },
    { "type": "bloom", "amount": 0.08, "radius": 12, "threshold": 170 }
  ]
}
```

Supported filter types:

- `canvas_weave`: `spacing`, `opacity`
- `subtle_grid`: `spacing`, `opacity`
- `grain`: `amount`, `strength`, optional `blur`
- `bloom`: `amount`, `radius`, `threshold`

`canvas_weave` and `subtle_grid` use the active theme `foreground` color by
default. Add `"color": "muted"` or `"color": "#RRGGBB"` to override.

Set `"enabled": false` on any filter to keep it in the config but skip it.

## Auto-update

Install a LaunchAgent watcher:

```sh
minwall install-agent
```

Installing the watcher also sets `"theme": "system"` in
`~/.config/minwall/config.json`. After that, the watcher re-renders and applies
the wallpaper when any of these change:

- `~/.config/minwall/todos.txt`
- `~/.config/minwall/config.json`
- `~/.config/minwall/ascii.txt`
- macOS appearance, between light and dark mode

Remove it with:

```sh
minwall uninstall-agent
```

## Development

```sh
git clone git@github.com:nathanhoulamy/minwall.git
cd minwall
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m unittest discover -s tests
```

## License

minwall is free software licensed under the GNU General Public License v3.0 or
later. See [LICENSE](LICENSE).
