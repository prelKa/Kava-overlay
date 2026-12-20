#!/usr/bin/env bash
set -euo pipefail

PURGE=0
for arg in "$@"; do
    case "$arg" in
        --purge) PURGE=1 ;;
        -h|--help)
            echo "Usage: ./uninstall.sh [--purge]"
            echo "  --purge   also remove ~/.config/cava-overlay (settings, secrets, offsets)"
            exit 0
            ;;
        *)
            echo "Unknown option: $arg" >&2
            exit 1
            ;;
    esac
done

BIN_DIR="$HOME/.local/bin"
SHARE_DIR="$HOME/.local/share/cava-overlay"
CFG_DIR="$HOME/.config/cava-overlay"
SYS_UNIT="$HOME/.config/systemd/user/cava-overlay.service"

if command -v systemctl >/dev/null 2>&1; then
    systemctl --user disable --now cava-overlay.service 2>/dev/null || true
fi

if [ -x "$BIN_DIR/cava-ide-setup" ]; then
    "$BIN_DIR/cava-ide-setup" --restore 2>/dev/null || echo "Подсказка: если VSCodium/VS Code патчился с sudo, запусти: sudo $BIN_DIR/cava-ide-setup --restore"
fi

rm -f "$SYS_UNIT"
if command -v systemctl >/dev/null 2>&1; then
    systemctl --user daemon-reload 2>/dev/null || true
fi

rm -f "$BIN_DIR/cava-overlay" "$BIN_DIR/cava-wallpapers" "$BIN_DIR/cava-ide-setup"
rm -rf "$SHARE_DIR"

if [ "$PURGE" -eq 1 ]; then
    rm -rf "$CFG_DIR"
    echo "Удалены все файлы, включая $CFG_DIR."
else
    rm -f "$CFG_DIR/doki-live.js"
    echo "Удалено. Настройки в $CFG_DIR сохранены (для полного удаления: ./uninstall.sh --purge)."
fi
