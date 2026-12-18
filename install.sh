#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"
CFG_DIR="$HOME/.config/cava-overlay"
SYS_DIR="$HOME/.config/systemd/user"

missing=()
for cmd in python3 cava pactl; do
    command -v "$cmd" >/dev/null 2>&1 || missing+=("$cmd")
done

if ! python3 -c "import gi; gi.require_version('Gtk','3.0'); gi.require_version('GtkLayerShell','0.1')" 2>/dev/null; then
    missing+=("python3-gobject / gtk-layer-shell")
fi

if [ ${#missing[@]} -gt 0 ]; then
    echo "Не хватает зависимостей: ${missing[*]}"
    echo "Fedora / Bazzite:  sudo dnf install cava python3-gobject gtk-layer-shell pulseaudio-utils"
    echo "Arch:              sudo pacman -S cava python3-gobject gtk-layer-shell libpulse"
    echo "Ubuntu / Debian:   sudo apt install cava python3-gi gir1.2-gtklayershell-0.1 pulseaudio-utils"
    exit 1
fi

mkdir -p "$BIN_DIR" "$CFG_DIR" "$SYS_DIR"
install -m 755 "$REPO_DIR/cava-overlay" "$BIN_DIR/cava-overlay"
install -m 755 "$REPO_DIR/cava-wallpapers" "$BIN_DIR/cava-wallpapers"
if [ -f "$REPO_DIR/cava-ide-setup" ]; then
    install -m 755 "$REPO_DIR/cava-ide-setup" "$BIN_DIR/cava-ide-setup"
fi
if [ -f "$REPO_DIR/doki-live.js" ]; then
    install -m 644 "$REPO_DIR/doki-live.js" "$CFG_DIR/doki-live.js"
fi

if [ ! -f "$CFG_DIR/cava.conf" ]; then
    install -m 644 "$REPO_DIR/config/cava.conf" "$CFG_DIR/cava.conf"
fi

install -m 644 "$REPO_DIR/systemd/cava-overlay.service" "$SYS_DIR/cava-overlay.service"
systemctl --user daemon-reload
systemctl --user enable cava-overlay.service
systemctl --user restart cava-overlay.service

"$BIN_DIR/cava-wallpapers" index || true
if [ -x "$BIN_DIR/cava-ide-setup" ]; then
    "$BIN_DIR/cava-ide-setup" || echo "Подсказка: если VSCodium/VS Code установлен системно, запусти: sudo $BIN_DIR/cava-ide-setup"
fi
echo "Готово. ПКМ по пилюле — настройки, ЛКМ — раскрыть текст."
