# Kava-overlay

[Русский](README.md) | [English](README.en.md)

A set of Linux (Wayland) scripts combining a floating Spotify lyrics overlay, a transparent Cava audio visualizer, cover-matched wallpaper switching, and live Doki theme synchronization for VSCodium / VS Code.

Written primarily for personal use (Bazzite, KDE Plasma 6 Wayland, PipeWire, desktop Spotify).

https://github.com/user-attachments/assets/28458067-6051-4c92-8ab0-3729f649dae0

## Features

- **Lyrics overlay (`cava-overlay`)**: a compact top pill that expands on left-click into a scrollable lyrics card with click-to-seek lines, playback controls (`Previous`, `Play/Pause`, `Next`), pause-hold behavior, and a draggable 3-tab inline settings menu (`Lyrics`, `Wallpapers`, `VSCodium / VS Code`) with a live `RU / EN` language switch. A separate visual Layout Editor (right-click → `Layout`) lets you move, resize, and configure the pill and equalizer independently across monitors, with a live-preview style gallery (`glass`, `neon`, `minimal`, `oled`, `aurora`, `outline`, and `custom`) and saved presets. Modules live in `cava_overlay/`.
- **Lyrics sources**: queries word-level sources in parallel (`SpicyLyrics` with an optional API key, `BetterLyrics` TTML, `LyricsPlus`), Spotify's internal `color-lyrics` web endpoint (not a public developer API, requires `sp_dc`), and `LRCLIB` fallback (Enhanced LRC and duration scaling for `slowed` / `sped up` / `nightcore` tracks). When `sp_dc` is configured, third-party timings are aligned to Spotify's master timestamps. Includes automatic vocal-band offset estimation via CAVA (`-300 ms to +80 ms`, line-synced third-party sources only — disabled for word-synced and `spotify-line`) and smoothing for clipped final words.
- **Cava visualizer**: transparent equalizer attachable to any screen edge (`bottom`, `top`, `left`, `right`) with 10 styles (`bars`, `wave`, `capsules`, `dots`, `mirror`, `line`, `led`, `ribbon`, `peaks`, `blocks`), smooth fade-in/out, and multi-monitor support. Captures only Spotify audio through a dedicated PipeWire null-sink (`cava_spotify_tap`).
- **Wallpapers (`cava-wallpapers`)**: indexes a local wallpaper directory and picks images matching the current album cover's palette and brightness.
- **VSCodium / VS Code themes (`cava-ide-setup` + `doki-live.js`)**: auto-detects VSCodium or VS Code, picks a matching dark theme from `unthrottled.doki-theme`, and smoothly updates the wallpaper, character sticker, and in-editor equalizer over a local WebSocket (`127.0.0.1:47891`) without restarting the editor.

## Dependencies

Requires: `python3`, `cava`, `pactl`, `pw-link`, `PyGObject` (`Gtk 3.0`, `Pango`, `cairo`), and `gtk-layer-shell`.

### Fedora (standard)

```bash
sudo dnf install cava python3-gobject gtk-layer-shell pulseaudio-utils pipewire-utils
```

### Bazzite (atomic Fedora image)

On Bazzite the root filesystem is read-only, so packages required by the host `python3` need to be layered via `rpm-ostree` followed by a reboot:

```bash
rpm-ostree install cava python3-gobject gtk-layer-shell pulseaudio-utils pipewire-utils
systemctl reboot
```

*(An Arch Linux command is also listed in `install.sh`, though development and testing were done on Bazzite + KDE Plasma 6 Wayland.)*

## Installation

```bash
git clone https://github.com/prelKa/Kava-overlay.git
cd Kava-overlay
chmod +x install.sh
./install.sh
```

The installer copies executables to `~/.local/bin/`, the `cava_overlay/` package to `~/.local/share/cava-overlay/`, places `cava.conf` and `doki-live.js` in `~/.config/cava-overlay/`, enables and starts the `cava-overlay.service` user unit, indexes local wallpapers, and attempts to patch VSCodium / VS Code.

If VSCodium or VS Code is installed system-wide (e.g. `/usr/share/code` or `/usr/share/vscodium`), run the IDE patcher with root permissions:

```bash
sudo ~/.local/bin/cava-ide-setup
```

Restart VSCodium / VS Code after patching.

## Spotify `sp_dc` authentication (optional)

Without `sp_dc`, the overlay uses `BetterLyrics`, `LyricsPlus`, and `LRCLIB`. If you want line-synced lyrics from Spotify's internal `color-lyrics` web endpoint (not a public developer API) and automatic alignment of third-party timings to Spotify's master, you can provide your browser's `sp_dc` cookie:

1. Open `https://open.spotify.com` and log in.
2. Open DevTools (`F12`) -> `Application -> Cookies -> https://open.spotify.com` (in Firefox: `Storage -> Cookies`) and copy the `sp_dc` value.
3. Save it to `~/.config/cava-overlay/secrets.json` readable only by your user:

```bash
mkdir -p ~/.config/cava-overlay
cat > ~/.config/cava-overlay/secrets.json << 'EOF'
{
  "sp_dc": "YOUR_SP_DC_TOKEN"
}
EOF
chmod 600 ~/.config/cava-overlay/secrets.json
```

4. Restart the service:

```bash
systemctl --user restart cava-overlay.service
```

**Security notice:** `sp_dc` is an active session cookie for your Spotify account. Do not publish `secrets.json`, commit it to Git, or share it with anyone (it is already listed in `.gitignore`).

## Usage & wallpapers

- Left-click the pill — expand or collapse the lyrics card.
- Right-click the pill (or the gear icon) — open inline settings; the Layout button opens the visual Layout Editor (right-click the pill or equalizer for per-element settings, `Esc` to exit).
- `Ctrl` + scroll wheel on the pill — nudge the current track's sync offset by `±50 ms` (saved in `~/.config/cava-overlay/sync_offsets.json`).
- Manage local wallpapers:

```bash
cava-wallpapers add ~/Downloads/wallpapers/
cava-wallpapers index
cava-wallpapers list
```

## Known limitations

- **Wayland + `wlr-layer-shell` only**: tested on KDE Plasma 6 (Wayland). Wallpaper switching supports `plasma-apply-wallpaperimage` (KDE) and `swww`; `gsettings` (GNOME) only covers wallpaper switching, as GNOME does not implement `wlr-layer-shell` for overlay positioning. Does not work on X11 or Windows.
- **IDE patch**: `cava-ide-setup` modifies `workbench.html` and checksums in `product.json` (keeping `.bak` and `.copy` backups). After updating VSCodium / VS Code, the patch needs to be re-applied.
- **Line-synced Spotify lyrics**: the internal `color-lyrics` endpoint provides line-level timings (`LINE_SYNCED`) only; `sp_dc` expires periodically and depends on current web-player TOTP parameters.
- **Auto-sync estimation**: runs on line-synced third-party sources only and relies on 3 clear vocal onsets after pauses (`>= 4 s`); tracks without pauses or with unusual timing can be adjusted per-track with `Ctrl` + scroll wheel on the pill or globally in settings.
- **KDE `plasmashell` restart**: restarting `plasmashell` can place the top panel above the overlay layer; run `systemctl --user restart cava-overlay.service` to restore it.
