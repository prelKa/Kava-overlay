from __future__ import annotations

import colorsys
import copy
import json
import logging
import os
import subprocess
import threading
import time
from typing import Any

log = logging.getLogger("cava-overlay")

BARS = 72
EQ_HEIGHT = 220
GAP_RATIO = 0.35
TRANSITION_MS = 1050.0

CONFIG_DIR = os.path.expanduser("~/.config/cava-overlay")
CACHE_DIR = os.path.expanduser("~/.cache/cava-overlay")
CAVA_CONF = os.path.join(CONFIG_DIR, "cava.conf")
SPICY_KEY_PATH = os.path.join(CONFIG_DIR, "spicy.key")
SECRETS_PATH = os.path.join(CONFIG_DIR, "secrets.json")
SETTINGS_PATH = os.path.join(CONFIG_DIR, "settings.json")
PALETTE_PATH = os.path.join(CONFIG_DIR, "palette.json")
TRACK_OFFSETS_PATH = os.path.join(CONFIG_DIR, "sync_offsets.json")
TRACK_SOURCES_PATH = os.path.join(CONFIG_DIR, "track_sources.json")

SPOTIFY_BUS = "org.mpris.MediaPlayer2.spotify"
MPRIS_PATH = "/org/mpris/MediaPlayer2"
MPRIS_PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"

DEFAULT_STOPS: list[tuple[float, float, float]] = [
    (0.58, 0.88, 0.92),
    (0.74, 0.70, 0.96),
    (0.96, 0.70, 0.82),
]

DEFAULT_SETTINGS: dict[str, Any] = {
    "sync_offset_ms": 0,
    "progress_smooth": 0.12,
    "line_anim_speed": 0.038,
    "word_swell": 0.06,
    "glow_intensity": 1.0,
    "show_embers": True,
    "embers_speed": 2.5,
    "show_lyrics_pill": True,
    "show_bottom_cava": True,
    "show_secondary_cava": True,
    "lyrics_on_top": False,
    "show_mini_wave": True,
    "pill_max_width": 920,
    "pill_y_offset": 6,
    "pill_x": None,
    "pill_y": None,
    "pill_scale": 1.0,
    "pill_style": "glass",
    "pill_opacity": 0.78,
    "pill_radius": 12,
    "pill_custom_hue": 0.62,
    "pill_custom_luma": 0.14,
    "pill_custom_text": 0.96,
    "pill_custom_opacity": 0.84,
    "pill_custom_radius": 12,
    "pill_custom_scale": 1.0,
    "pill_custom_width": 700,
    "pill_border_width": 0.0,
    "pill_border_alpha": 1.0,
    "pill_border_mode": "auto",
    "pill_border_hue": 0.58,
    "font_family": "",
    "font_size": 0,
    "pill_presets": [],
    "eq_presets": [],
    "eq_style": "bars",
    "eq_bars": 72,
    "eq_height": 220,
    "eq_width_pct": 1.0,
    "eq_x": 0.5,
    "eq_edge": "bottom",
    "eq_margin": 0,
    "eq_smooth": 0.22,
    "eq_gap": 0.35,
    "eq_color_mode": "cover",
    "eq_custom_hue": 0.58,
    "eq_alpha": 1.0,
    "sec_eq_edge": "top",
    "sec_eq_height": 220,
    "sec_eq_width_pct": 1.0,
    "sec_eq_x": 0.5,
    "sec_eq_margin": 0,
    "sec_eq_style": "",
    "wp_enabled": True,
    "language": "ru" if (os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or "").lower().startswith("ru") else "en",
    "codium_doki_sync": True,
    "ide_eq_enabled": True,
    "ide_eq_opacity": 0.22,
    "ide_eq_height": 110,
    "ide_sticker_enabled": True,
    "ide_sticker_size": 220,
    "ide_wp_enabled": True,
    "wp_trans_mode": "random",
    "wp_trans_ms": 1050,
    "use_lyricsplus": True,
    "use_lrclib": True,
    "auto_sync": True,
    "pill_romanize": "off",
    "pill_wait_style": "auto",
    "pill_wait_morph": "auto",
    "word_fallback_sweep": False,
    "clear_cache_ts": 0,
}


def setup_logging() -> None:
    level_name = os.environ.get("CAVA_OVERLAY_LOG", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


def load_settings() -> dict[str, Any]:
    cfg = dict(DEFAULT_SETTINGS)
    try:
        with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            cfg.update(data)
    except FileNotFoundError:
        pass
    except Exception as exc:
        log.warning("Failed to load settings from %s: %s", SETTINGS_PATH, exc)
    return cfg


_save_lock = threading.Lock()
_save_timer: threading.Timer | None = None
_last_written_mtime: float = 0.0


def _write_settings_now(snapshot: dict[str, Any]) -> None:
    global _last_written_mtime
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        tmp = SETTINGS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(snapshot, f, ensure_ascii=False, indent=2)
        os.replace(tmp, SETTINGS_PATH)
        _last_written_mtime = os.path.getmtime(SETTINGS_PATH)
    except Exception as exc:
        log.warning("Failed to save settings to %s: %s", SETTINGS_PATH, exc)


def active_pill_geom(cfg: dict[str, Any] | None = None) -> tuple[float, float, float, float]:
    src = APP_SETTINGS if cfg is None else cfg
    if src.get("pill_style", "glass") == "custom":
        return (
            float(src.get("pill_custom_opacity", 0.84)),
            float(src.get("pill_custom_radius", 12)),
            float(src.get("pill_custom_scale", 1.0)),
            float(src.get("pill_custom_width", 700)),
        )
    return (
        float(src.get("pill_opacity", 0.78)),
        float(src.get("pill_radius", 12)),
        float(src.get("pill_scale", 1.0)),
        float(src.get("pill_max_width", 920)),
    )


def custom_pill_colors(cfg: dict[str, Any] | None = None) -> tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]:
    src = APP_SETTINGS if cfg is None else cfg
    hue = clamp(float(src.get("pill_custom_hue", 0.62)), 0.0, 1.0)
    lum = clamp(float(src.get("pill_custom_luma", 0.14)), 0.0, 1.0)
    txt = clamp(float(src.get("pill_custom_text", 0.96)), 0.0, 1.0)
    sat = 0.48 if 0.06 < lum < 0.94 else 0.0
    bg = colorsys.hls_to_rgb(hue, lum, sat)
    b_lum = clamp(lum + (0.28 if lum < 0.5 else -0.24), 0.0, 1.0)
    border = colorsys.hls_to_rgb(hue, b_lum, min(0.80, sat + 0.20))
    fg = (txt, txt, txt)
    return bg, fg, border


def save_settings(cfg: dict[str, Any], immediate: bool = False) -> None:
    global _save_timer
    snapshot = copy.deepcopy(dict(cfg))
    if immediate:
        with _save_lock:
            if _save_timer is not None:
                _save_timer.cancel()
                _save_timer = None
        _write_settings_now(snapshot)
        return
    with _save_lock:
        if _save_timer is not None:
            _save_timer.cancel()
        _save_timer = threading.Timer(0.18, _write_settings_now, args=(snapshot,))
        _save_timer.daemon = True
        _save_timer.start()


def replace_settings(new_cfg: dict[str, Any]) -> None:
    """Update APP_SETTINGS in place without briefly emptying it."""
    stale = [k for k in list(APP_SETTINGS.keys()) if k not in new_cfg]
    APP_SETTINGS.update(new_cfg)
    for k in stale:
        APP_SETTINGS.pop(k, None)


def get_last_written_mtime() -> float:
    return _last_written_mtime


_track_offsets_cache: dict[str, int] | None = None


def load_track_offsets() -> dict[str, int]:
    global _track_offsets_cache
    if _track_offsets_cache is not None:
        return _track_offsets_cache
    out: dict[str, int] = {}
    try:
        with open(TRACK_OFFSETS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            for k, v in data.items():
                if isinstance(k, str) and isinstance(v, (int, float)):
                    out[k] = max(-10000, min(10000, int(round(v))))
    except FileNotFoundError:
        pass
    except Exception as exc:
        log.debug("Failed to load track sync offsets: %s", exc)
    _track_offsets_cache = out
    return out


def _source_family(source: str) -> str:
    s = str(source or "").strip().lower()
    if not s:
        return ""
    for fam in ("betterlyrics", "lyricsplus", "lrclib", "spotify", "spicy"):
        if s == fam or s.startswith(f"{fam}-"):
            return fam
    return s.split("-", 1)[0]


def get_track_sync_offset_ms(track_id: str, source: str = "") -> int:
    if not track_id:
        return 0
    offsets = load_track_offsets()
    tid = str(track_id)
    fam = _source_family(source)
    if fam:
        scoped = f"{tid}::{fam}"
        if scoped in offsets:
            return int(offsets[scoped])
        legacy = offsets.get(tid)
        # Do not inherit poisoned giant legacy offsets (>2.5s) across different lyrics sources
        if legacy is not None and abs(int(legacy)) <= 2500:
            return int(legacy)
        return 0
    return int(offsets.get(tid, 0))


def set_track_sync_offset_ms(track_id: str, offset_ms: int, source: str = "") -> int:
    if not track_id:
        return 0
    offsets = load_track_offsets()
    tid = str(track_id)
    fam = _source_family(source)
    key = f"{tid}::{fam}" if fam else tid
    val = max(-10000, min(10000, int(round(offset_ms))))
    if val == 0:
        offsets.pop(key, None)
    else:
        offsets[key] = val
    if fam:
        offsets.pop(tid, None)
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        tmp = TRACK_OFFSETS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(offsets, f, ensure_ascii=False, indent=2)
        os.replace(tmp, TRACK_OFFSETS_PATH)
    except Exception as exc:
        log.warning("Failed to save track sync offsets: %s", exc)
    return val


_track_sources_cache: dict[str, str] | None = None


def load_track_sources() -> dict[str, str]:
    global _track_sources_cache
    if _track_sources_cache is not None:
        return _track_sources_cache
    out: dict[str, str] = {}
    try:
        with open(TRACK_SOURCES_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            for k, v in data.items():
                if isinstance(k, str) and isinstance(v, str) and v:
                    out[k] = v
    except FileNotFoundError:
        pass
    except Exception as exc:
        log.debug("Failed to load track sources: %s", exc)
    _track_sources_cache = out
    return out


def get_track_source_pref(track_id: str) -> str:
    if not track_id:
        return ""
    return str(load_track_sources().get(str(track_id), ""))


def set_track_source_pref(track_id: str, source: str) -> None:
    if not track_id:
        return
    prefs = load_track_sources()
    if not source:
        prefs.pop(str(track_id), None)
    else:
        prefs[str(track_id)] = str(source)
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        tmp = TRACK_SOURCES_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(prefs, f, ensure_ascii=False, indent=2)
        os.replace(tmp, TRACK_SOURCES_PATH)
    except Exception as exc:
        log.warning("Failed to save track source preference: %s", exc)


def detect_wallpaper_dir() -> str:
    for cand in ("~/Изображения/Wallpapers", "~/Pictures/Wallpapers"):
        p = os.path.expanduser(cand)
        if os.path.isdir(p):
            return p
    try:
        out = subprocess.check_output(["xdg-user-dir", "PICTURES"], text=True, timeout=1).strip()
        if out:
            return os.path.join(out, "Wallpapers")
    except Exception:
        pass
    return os.path.expanduser("~/Pictures/Wallpapers")


_detect_wallpaper_dir = detect_wallpaper_dir
APP_SETTINGS: dict[str, Any] = load_settings()
WALLPAPER_DIR = detect_wallpaper_dir()
WALLPAPER_INDEX = os.path.join(WALLPAPER_DIR, "index.json")


def to_pastel(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
    h, s, v = colorsys.rgb_to_hsv(*rgb)
    if s > 0.10:
        s = min(0.85, s * 0.80 + 0.04)
        v = max(0.58, min(0.95, v * 0.74 + 0.24))
    else:
        v = max(0.45, min(0.88, v * 0.80 + 0.14))
    return colorsys.hsv_to_rgb(h, s, v)


def hex_to_rgb(hx: str | None) -> tuple[float, float, float]:
    s = (hx or "").strip().lstrip("#")
    if len(s) >= 6:
        try:
            return (int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0)
        except ValueError:
            pass
    return (0.12, 0.12, 0.16)


def ease_in_out_cubic(t: float) -> float:
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    if t < 0.5:
        return 4.0 * t * t * t
    return 1.0 - pow(-2.0 * t + 2.0, 3) / 2.0


def ease_out_expo(t: float) -> float:
    if t <= 0.0:
        return 0.0
    return 1.0 if t >= 1.0 else 1.0 - pow(2.0, -9.0 * t)


def ease_out_cubic(t: float) -> float:
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    u = 1.0 - t
    return 1.0 - u * u * u


def clamp(val: float, lo: float, hi: float) -> float:
    return lo if val < lo else (hi if val > hi else val)


def now_mono() -> float:
    return time.monotonic()
