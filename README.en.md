# Kava-overlay

[Русский](README.md) | [English](README.en.md)

A Wayland music overlay for Linux: floating lyrics for Spotify and other MPRIS players, a Cava equalizer, cover-matched wallpaper switching, and optional live Doki theme sync for VSCodium / VS Code.

Built for my own setup (Bazzite, KDE Plasma 6 Wayland, PipeWire). Works without Spotify login.

https://github.com/user-attachments/assets/28458067-6051-4c92-8ab0-3729f649dae0

## Features

- Support for Spotify and any MPRIS player (browsers with YouTube Music / SoundCloud, VLC, mpv, etc.) with isolated PipeWire audio capture
- Line- and word-synced lyrics (Spotify, BetterLyrics, LyricsPlus, LRCLIB, optional SpicyLyrics)
- 10 equalizer styles attachable to any screen edge (`bottom`, `top`, `left`, `right`)
- Separate visual Layout & Theme Editor (`Layout`): custom font & size, border, EQ color, Undo/Redo, Before/After, and `*.kava.json` theme export/import
- Multi-monitor support
- Cover-matched wallpaper switching
- Live `RU / EN` language switch
- Optional VS Code / VSCodium theme sync (installed only with `--with-ide`)

## Dependencies

`python3`, `cava`, `pactl`, `pw-link`, `PyGObject` (`Gtk 3.0`, `Pango`, `cairo`), `gtk-layer-shell`.

```bash
# Fedora
sudo dnf install cava python3-gobject python3-cairo gtk-layer-shell pulseaudio-utils pipewire-utils

# Bazzite (rpm-ostree + reboot)
rpm-ostree install cava python3-gobject python3-cairo gtk-layer-shell pulseaudio-utils pipewire-utils
systemctl reboot
```

*(Arch and Ubuntu/Debian commands are listed in `install.sh`.)*

## Install

```bash
git clone https://github.com/prelKa/Kava-overlay.git
cd Kava-overlay
./install.sh
```

Run it **without `sudo`** (if downloading a ZIP stripped execute permissions, run `bash install.sh`). On Fedora/Arch/Ubuntu/Debian, if dependencies are missing, the installer prints the command and offers to install them.

The installer does not touch VS Code / VSCodium by default. To enable IDE theme sync:

```bash
./install.sh --with-ide
# for system-wide IDE installs:
sudo ~/.local/bin/cava-ide-setup
```

Restart your editor after patching. After IDE updates, re-run the patch.

## Uninstall

```bash
./uninstall.sh
```

Stops the service, removes installed files, and restores `workbench.html` from `.bak` if patched. If you patched the IDE with `sudo`, run `sudo ~/.local/bin/cava-ide-setup --restore` first. Pass `--purge` to also remove `~/.config/cava-overlay`.

## Usage

- Left-click pill — expand / collapse lyrics card; click a line to seek
- Right-click pill (or gear icon) — `Layout` (quick access & styles), `Wallpapers` (with `RU / EN`), and `VSCodium / VS Code` tabs
- Inside the editor (`Open layout editor` / `Themes` / `Font` / `Sync`): right-click the pill or equalizer for its settings, `Ctrl+Z` / `Ctrl+Shift+Z` for Undo/Redo, `Esc` to exit
- `Ctrl` + scroll wheel on pill — nudge current track sync offset (`±50 ms`)

Wallpapers:

```bash
cava-wallpapers add ~/Downloads/wallpapers/
cava-wallpapers index
cava-wallpapers list
```

## Limitations

- Requires Wayland with `wlr-layer-shell` (tested on KDE Plasma 6). Overlay positioning does not work on GNOME, X11, or Windows.
- Auto-sync runs on line-synced third-party sources only (`-300 ms to +80 ms`, after pauses `>= 4 s`); disabled for word-synced sources and `spotify-line`.
- After restarting `plasmashell`, the top panel may cover the overlay — run `systemctl --user restart cava-overlay.service`.

## Optional: Spotify `sp_dc` cookie

Not required — BetterLyrics, LyricsPlus, and LRCLIB work out of the box. If you want Spotify's line-synced `color-lyrics` endpoint (internal web API, not public) and timing alignment against it:

1. Open `https://open.spotify.com`, open DevTools (`F12`) → `Application → Cookies` (Firefox: `Storage → Cookies`), and copy `sp_dc`.
2. Save it to `~/.config/cava-overlay/secrets.json`:

```bash
mkdir -p ~/.config/cava-overlay
cat > ~/.config/cava-overlay/secrets.json << 'EOF'
{
  "sp_dc": "YOUR_SP_DC_TOKEN"
}
EOF
chmod 600 ~/.config/cava-overlay/secrets.json
systemctl --user restart cava-overlay.service
```

`sp_dc` is an active session cookie. Never commit or share `secrets.json` (already in `.gitignore`). It expires periodically and needs to be refreshed.
