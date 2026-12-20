#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"
SHARE_DIR="$HOME/.local/share/cava-overlay"
CFG_DIR="$HOME/.config/cava-overlay"
SYS_DIR="$HOME/.config/systemd/user"

WITH_IDE=0
for arg in "$@"; do
    case "$arg" in
        --with-ide) WITH_IDE=1 ;;
        -h|--help)
            echo "Usage: ./install.sh [--with-ide]"
            echo "  --with-ide   also patch VSCodium / VS Code for live theme sync"
            exit 0
            ;;
        *)
            echo "Unknown option: $arg" >&2
            exit 1
            ;;
    esac
done

missing=()
for cmd in python3 cava pactl pw-link; do
    command -v "$cmd" >/dev/null 2>&1 || missing+=("$cmd")
done

if ! python3 -c "import cairo, gi; gi.require_version('Gtk','3.0'); gi.require_version('Pango','1.0'); gi.require_version('PangoCairo','1.0'); gi.require_version('GtkLayerShell','0.1')" 2>/dev/null; then
    missing+=("python3-gobject / python3-cairo / gtk-layer-shell")
fi

if [ ${#missing[@]} -gt 0 ]; then
    echo "Не хватает зависимостей: ${missing[*]}"
    echo "Fedora / Bazzite:  sudo dnf install cava python3-gobject python3-cairo gtk-layer-shell pulseaudio-utils pipewire-utils"
    echo "Arch:              sudo pacman -S cava python-gobject python-cairo gtk-layer-shell libpulse pipewire"
    echo "Ubuntu / Debian:   sudo apt install cava python3-gi python3-cairo gir1.2-pango-1.0 gir1.2-gtklayershell-0.1 pulseaudio-utils pipewire-bin"
    exit 1
fi

mkdir -p "$BIN_DIR" "$SHARE_DIR" "$CFG_DIR" "$SYS_DIR"
rm -rf "$SHARE_DIR/cava_overlay"
cp -r "$REPO_DIR/cava_overlay" "$SHARE_DIR/cava_overlay"
find "$SHARE_DIR/cava_overlay" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true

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
if [ "$WITH_IDE" -eq 1 ] && [ -x "$BIN_DIR/cava-ide-setup" ]; then
    "$BIN_DIR/cava-ide-setup" || echo "Подсказка: если VSCodium/VS Code установлен системно, запусти: sudo $BIN_DIR/cava-ide-setup"
else
    echo "IDE не изменялась. Для синхронизации тем VS Code / VSCodium запусти: ./install.sh --with-ide (или $BIN_DIR/cava-ide-setup)"
fi
echo "Готово. ЛКМ — раскрыть текст, ПКМ — настройки, Ctrl+колёсико — сдвиг синхронизации (±50 мс)."
