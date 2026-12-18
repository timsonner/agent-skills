---
name: drive-hyprland
description: >
  Drive a live Hyprland desktop on the local Linux session: list and focus
  windows, switch workspaces, move the cursor, click (ydotool), type (wtype),
  screenshot, and open URLs. Use when the user wants to click around the
  desktop, switch workspace, focus an app, type into a window, take a window
  screenshot, open a site, navigate the compositor, or runs /drive-hyprland.
  Not for editing Hyprland config. Not the Windows/RDP workstation-drive loop.
author: Tim Sonner
license: MIT
---

# Drive Hyprland

Operate the **local** Hyprland compositor (Lua config, Hyprland 0.55+). This is
the Linux counterpart of `windows-ui-inject`. It is **not**
`agent-workstation-drive` (that loop is Windows mstsc + a GNOME/KDE container).

Helper (next to this file): `scripts/hypr-drive`  
After harness install: `~/.grok/skills/drive-hyprland/scripts/hypr-drive`

Legacy `hyprctl dispatch workspace 5` / `focuswindow address:0x…` **fails** on
Lua config. Always dispatch Lua. `hl.dsp.*` returns a **dispatcher table** and
does nothing until `hl.dispatch(...)`.

## Setup (host)

Needs: Hyprland session, `hyprctl`, `python3`, `grim`. Clicks need `ydotool` +
`ydotoold`. Typing needs `wtype`.

```bash
# from this skill directory (clone of agent-skills)
./scripts/install.sh host
./scripts/install.sh verify
```

What `install.sh host` does (and what you must run with sudo when it prints):

1. Packages: `ydotool` `wtype` `grim` (`omarchy pkg add` if present, else `pacman -S`).
2. User in group `input` (`sudo usermod -aG input "$USER"` — **re-login** if newly added).
3. `/dev/uinput` → `0660 root:input`. The package ships
   `/usr/lib/udev/rules.d/80-uinput.rules` but the node often boots as
   `root:root 600`. `udevadm trigger --name-match=uinput` may print
   `Invalid argument`; `chgrp`/`chmod` is the reliable fix.
4. `systemctl --user enable --now ydotool.service`
5. Socket: `$XDG_RUNTIME_DIR/.ydotool_socket` (dotfile; `ls -l` that path).

Manual equivalent:

```bash
# packages
omarchy pkg add ydotool wtype grim   # or: sudo pacman -S --needed ydotool wtype grim

sudo usermod -aG input "$USER"       # then log out/in if this is new
sudo udevadm control --reload
sudo chgrp input /dev/uinput
sudo chmod 0660 /dev/uinput
ls -l /dev/uinput                    # expect crw-rw---- root input

systemctl --user reset-failed ydotool.service
systemctl --user enable --now ydotool.service
ls -l "$XDG_RUNTIME_DIR/.ydotool_socket"
```

`ydotoold` logs `Permission denied` on `/dev/uinput` until step 3. After chmod,
`reset-failed` then `enable --now` if it hit start-limit.

## Install (harness)

Point the harness at this clone, **or** symlink the skill folder:

```bash
./scripts/install.sh harness          # ~/.grok/skills, ~/.claude/skills, ~/.cursor/skills
./scripts/install.sh harness grok     # Grok only
```

Preferred Grok load-from-clone (no copy):

```toml
# ~/.grok/config.toml
[skills]
paths = ["~/agent-skills"]
```

`install.sh harness` creates a **symlink** to this folder so the clone stays
source of truth.

## Inspect

```bash
./scripts/hypr-drive windows
./scripts/hypr-drive workspaces
./scripts/hypr-drive monitors
./scripts/hypr-drive active
```

`hyprctl clients -j`: `class`, `title`, `pid`, `address`, `at` `[x,y]`, `size`
`[w,h]`, `workspace.id` / `.name`, `monitor`, `mapped`, `hidden`, `floating`,
`xwayland`. `at` can be **negative** (monitor left of origin).

## Mutate (verified)

Switch workspace (`change_id` **renames** an id; do not use it to switch):

```bash
hyprctl dispatch 'hl.dsp.focus({ workspace = 1 })'
# or
hyprctl repl 'return hl.dispatch(hl.dsp.focus({ workspace = 1 }))'
```

Focus:

```bash
./scripts/hypr-drive focus-class google-chrome
./scripts/hypr-drive focus-title 'timsonner.com'
./scripts/hypr-drive focus-workspace 1
```

Cursor (layout coords, same space as `at`):

```bash
./scripts/hypr-drive cursor -100 200
```

URL in the existing Chrome/Chromium session (not omnibox typing):

```bash
./scripts/hypr-drive open-url https://example.com
```

Screenshot (grim; negative geometry is valid):

```bash
./scripts/hypr-drive screenshot-class google-chrome
```

Launch: `hyprctl dispatch 'hl.dsp.exec_cmd("ghostty")'`  
Close: `hl.dispatch(hl.dsp.window.close({ window = w }))`

## Compositor binds vs client keys

`wtype` / `hypr-drive combo` injects into the **focused client** (`zwp_virtual_keyboard_v1`). Hyprland never sees Super. `hypr-drive combo super+s` will not toggle the scratchpad.

Look up the bind, then run **that action**:

```bash
# Omarchy defaults: $OMARCHY_PATH/default/hypr/bindings/*.lua
# Live list: hyprctl binds -j  (Lua binds show dispatcher=__lua — you cannot
# re-invoke by that index; copy the action from the lua source.)
```

Do **not** wrap every Omarchy key in `hypr-drive`. Full list: `omarchy menu keybindings --print` or `~/Documents/omarchy-shortcuts-discussed.md`. Copy the **action**, then `hl.dispatch(...)` or run the command.

Stock Omarchy (modmask 64 = SUPER). Helpers only for the two we keep hitting:

| Key | Action |
|---|---|
| Super+S | `./scripts/hypr-drive scratchpad` → `toggle_special("scratchpad")` |
| Super+Alt+S | `hl.dsp.window.move({ workspace = "special:scratchpad", follow = false })` |
| Super+Space | `./scripts/hypr-drive menu` → `omarchy-menu toggle` |
| Super+1–0 | `hl.dsp.focus({ workspace = N })` — **0 is workspace 10** |
| Super+Tab / Shift+Tab | `hl.dsp.focus({ workspace = "e+1" })` / `"e-1"` |
| Super+Ctrl+Tab | `hl.dsp.focus({ workspace = "previous" })` |
| Super+Shift+N | `hl.dsp.window.move({ workspace = N })` (follows). Add `follow = false` for Shift+Alt |
| Super+Left/Right/Up/Down | `hl.dsp.focus({ direction = "l" })` — `l`/`r`/`u`/`d` |
| Ctrl+Alt+Tab | `hl.dsp.focus({ monitor = "+1" })` |
| Super+W | `hl.dsp.window.close()` |
| Super+T | `hl.dsp.window.float({ action = "toggle" })` |
| Super+F | `hl.dsp.window.fullscreen({ mode = "fullscreen" })` |
| Super+Alt+F | `hl.dsp.window.fullscreen({ mode = "maximized" })` |
| Super+J | `hl.dsp.layout("togglesplit")` |
| Super+G | `hl.dsp.group.toggle()` |
| Super+Alt+Tab | `hl.dsp.group.next()` |
| Super+Return | `omarchy-launch-terminal` / `{ omarchy = "terminal" }` |
| Super+O | **this machine:** `~/.config/hypr/window-pop-fit.sh` (not stock `omarchy-hyprland-window-pop`) |
| Alt+Tab | `cycle_next` + `bring_to_top` **unless** active class matches `freerdp` — then do **not** dispatch (Windows gets the keys) |
| Super+Shift+Alt+Left | `hl.dsp.workspace.move({ monitor = "l" })` |

Always `hl.dispatch(...)`. Example:

```bash
hyprctl dispatch 'hl.dsp.focus({ direction = "l" })'
hyprctl dispatch 'hl.dsp.window.fullscreen({ mode = "maximized" })'
```

**Not dispatchers** (in-app / `wtype` after focus): Ghostty splits (Ctrl+Shift+E/O), Herdr prefix (Ctrl+Space, release, then key), Omawrite Ctrl+P, font zoom.

**Do not add a helper for** Ctrl+Alt+Del (`omarchy-hyprland-window-close-all`).

`ydotool key` (uinput) *might* reach Hyprland as a real Super; prefer the dispatcher/`omarchy-menu` so the action does not depend on focus or key timing.

## Click and type

**Pointer:** move with Hyprland layout coords, then click at the current
pointer. Do **not** `ydotool mousemove --absolute` with Hyprland `at` values
(multi-monitor origin ≠ ydotool origin).

```bash
./scripts/hypr-drive cursor -803 313
./scripts/hypr-drive click left
```

Click codes: left `0xC0`, right `0xC1`, middle `0xC2`.

**Keyboard:** `wtype` (`zwp_virtual_keyboard_v1`) on Hyprland. Focus first.
Use this for **in-app** keys (Ctrl+L, Return, typing). Not for Super+… window-manager binds.

```bash
./scripts/hypr-drive focus-class google-chrome
./scripts/hypr-drive type 'hello'
./scripts/hypr-drive key Return
./scripts/hypr-drive combo ctrl+l
```

Prefer app IPC (`open-url`, `exec_cmd`) over synthesizing Chrome Ctrl+L.

### evdev keycodes for `ydotool key`

Syntax: `ydotool key <code>:1` press, `<code>:0` release. Combos press in order
and release in reverse, for example
`ydotool key --key-delay 30 29:1 46:1 46:0 29:0` for Ctrl+C. Super tap:
`ydotool key 125:1 125:0`.

Typing fallback order: `ydotool type --key-delay 50 -- '<text>'`, then
`wtype '<text>'` if present, then per-character `ydotool key` events
(`code:1 code:0`, wrapped in `42:1` and `42:0` when Shift is needed). On
Hyprland prefer `wtype` (`hypr-drive type`) for in-app typing.

| Key names | Code |
|---|---|
| esc, escape | 1 |
| 1 to 9, 0 | 2 to 11 |
| minus, - | 12 |
| equal, = | 13 |
| backspace | 14 |
| tab | 15 |
| q w e r t y u i o p | 16 to 25 |
| leftbrace, [ | 26 |
| rightbrace, ] | 27 |
| enter, return | 28 |
| leftctrl, ctrl, control | 29 |
| a s d f g h j k l | 30 to 38 |
| semicolon, ; | 39 |
| apostrophe, ' | 40 |
| grave, ` | 41 |
| leftshift, shift | 42 |
| backslash, \\ | 43 |
| z x c v b n m | 44 to 50 |
| comma, , | 51 |
| dot, period, . | 52 |
| slash, / | 53 |
| rightshift | 54 |
| leftalt, alt | 56 |
| space | 57 |
| capslock | 58 |
| f1 to f10 | 59 to 68 |
| f11, f12 | 87, 88 |
| rightctrl | 97 |
| rightalt | 100 |
| home | 102 |
| up | 103 |
| pageup | 104 |
| left | 105 |
| right | 106 |
| end | 107 |
| down | 108 |
| pagedown | 109 |
| insert | 110 |
| delete | 111 |
| leftmeta, super, meta, win | 125 |
| rightmeta | 126 |

Continuous capture and frame watching: `wayland-screen-watch`.

## Do not

- `hyprctl dispatch workspace 5` or `focuswindow address:0x…`
- Call `hl.dsp.focus(...)` without `hl.dispatch`
- Use `hl.dsp.workspace.change_id` to switch workspaces
- Edit `~/.config/hypr/` from this skill
- Drive this session with `agent-workstation-drive` / `windows-ui-inject`
- `wtype` / `combo super+…` for compositor binds (scratchpad, menu, workspaces)

## Dispatchers

Wiki: https://wiki.hypr.land/Configuring/Basics/Dispatchers/

| Goal | Call |
|---|---|
| Workspace | `hl.dsp.focus({ workspace = N })` also `"+1"`, `"previous"`, `"special:name"` |
| Window | `hl.dsp.focus({ window = w })` |
| Direction | `hl.dsp.focus({ direction = "l" })` — `l`/`r`/`u`/`d` |
| Monitor | `hl.dsp.focus({ monitor = "DP-2" })` |
| Move window to ws | `hl.dsp.window.move({ workspace = 3, window = w, follow = true })` |
| Cursor | `hl.dsp.cursor.move({ x, y })` |
| Shortcut | `hl.dsp.send_shortcut({ mods = "CTRL", key = "L", window = w })` |

After a mutate, re-read `hypr-drive active`. Do not assume focus stuck.
