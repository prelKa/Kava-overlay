from __future__ import annotations

import json
import os
import re
from typing import Any

from .config import APP_SETTINGS, CONFIG_DIR, DEFAULT_SETTINGS, clamp, save_settings

THEMES_DIR = os.path.join(CONFIG_DIR, "themes")
THEME_FORMAT = "kava-theme"
THEME_VERSION = 1

THEME_KEYS: tuple[str, ...] = (
    # Pill appearance
    "pill_style",
    "pill_opacity",
    "pill_radius",
    "pill_scale",
    "pill_max_width",
    "pill_custom_hue",
    "pill_custom_luma",
    "pill_custom_text",
    "pill_custom_opacity",
    "pill_custom_radius",
    "pill_custom_scale",
    "pill_custom_width",
    "pill_border_width",
    "pill_border_alpha",
    "pill_border_mode",
    "pill_border_hue",
    "show_mini_wave",
    # Typography & lyric effects
    "font_family",
    "font_size",
    "word_swell",
    "glow_intensity",
    "show_embers",
    # Equalizer appearance
    "eq_style",
    "eq_edge",
    "eq_height",
    "eq_width_pct",
    "eq_bars",
    "eq_smooth",
    "eq_gap",
    "eq_color_mode",
    "eq_custom_hue",
    "eq_alpha",
)

PILL_STYLE_KEYS: tuple[str, ...] = (
    "glass",
    "neon",
    "minimal",
    "oled",
    "aurora",
    "outline",
    "custom",
)

PILL_STYLE_PRESETS: dict[str, tuple[float, int, float]] = {
    "glass": (0.78, 12, 1.0),
    "neon": (0.82, 14, 1.5),
    "minimal": (0.68, 10, 0.65),
    "oled": (0.96, 12, 1.1),
    "aurora": (0.84, 14, 1.25),
    "outline": (0.72, 12, 1.0),
    "custom": (0.84, 12, 0.8),
}

EQ_STYLE_KEYS: tuple[str, ...] = (
    "bars",
    "wave",
    "capsules",
    "dots",
    "mirror",
    "line",
    "led",
    "ribbon",
    "peaks",
    "blocks",
)
EQ_EDGE_KEYS: tuple[str, ...] = ("bottom", "top", "left", "right")

_PILL_STYLES = set(PILL_STYLE_KEYS) | {"paper", "kraft", "frost", "crt"}
_EQ_STYLES = set(EQ_STYLE_KEYS)
_EQ_EDGES = set(EQ_EDGE_KEYS)

_NUMERIC_BOUNDS: dict[str, tuple[float, float, bool]] = {
    "pill_opacity": (0.30, 1.0, False),
    "pill_radius": (4.0, 26.0, True),
    "pill_scale": (0.70, 1.55, False),
    "pill_max_width": (360.0, 2400.0, True),
    "pill_custom_hue": (0.0, 1.0, False),
    "pill_custom_luma": (0.02, 0.96, False),
    "pill_custom_text": (0.06, 1.0, False),
    "pill_custom_opacity": (0.30, 1.0, False),
    "pill_custom_radius": (4.0, 26.0, True),
    "pill_custom_scale": (0.70, 1.55, False),
    "pill_custom_width": (360.0, 2400.0, True),
    "pill_border_width": (0.0, 4.5, False),
    "pill_border_alpha": (0.0, 1.0, False),
    "pill_border_hue": (0.0, 1.0, False),
    "font_size": (0.0, 28.0, True),
    "word_swell": (0.0, 0.14, False),
    "glow_intensity": (0.0, 2.0, False),
    "eq_height": (60.0, 520.0, True),
    "eq_width_pct": (0.20, 1.0, False),
    "eq_bars": (16.0, 72.0, True),
    "eq_smooth": (0.06, 0.75, False),
    "eq_gap": (0.08, 0.75, False),
    "eq_custom_hue": (0.0, 1.0, False),
    "eq_alpha": (0.20, 1.0, False),
}
_BOOL_KEYS = {"show_mini_wave", "show_embers"}
_SAFE_NAME_RE = re.compile(r"[^\wа-яА-ЯёЁ\-\s\.]+", re.U)


def sanitize_theme_name(name: str) -> str:
    cleaned = _SAFE_NAME_RE.sub("", (name or "").strip()).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned[:48]


def _slug_filename(name: str) -> str:
    base = re.sub(r"[^a-zA-Z0-9а-яА-ЯёЁ_-]+", "-", name.strip()).strip("-_").lower()
    if not base:
        base = "theme"
    return f"{base[:48]}.kava.json"


def sanitize_theme_values(raw: dict[str, Any] | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if not isinstance(raw, dict):
        return out
    for key in THEME_KEYS:
        if key not in raw:
            continue
        val = raw[key]
        if key in _NUMERIC_BOUNDS:
            lo, hi, is_int = _NUMERIC_BOUNDS[key]
            try:
                num = float(val)
            except (TypeError, ValueError):
                continue
            num = clamp(num, lo, hi)
            out[key] = int(round(num)) if is_int else round(num, 4)
        elif key in _BOOL_KEYS:
            if isinstance(val, bool):
                out[key] = val
        elif key == "pill_style":
            s = str(val).strip().lower()
            if s in _PILL_STYLES:
                out[key] = s
        elif key == "pill_border_mode":
            s = str(val).strip().lower()
            if s in ("auto", "custom"):
                out[key] = s
        elif key == "eq_style":
            s = str(val).strip().lower()
            if s in _EQ_STYLES:
                out[key] = s
        elif key == "eq_edge":
            s = str(val).strip().lower()
            if s in _EQ_EDGES:
                out[key] = s
        elif key == "eq_color_mode":
            s = str(val).strip().lower()
            if s in ("cover", "custom"):
                out[key] = s
        elif key == "font_family":
            out[key] = str(val or "").strip()[:64]
    return out


def snapshot_current_theme(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    src = APP_SETTINGS if settings is None else settings
    return sanitize_theme_values({k: src.get(k, DEFAULT_SETTINGS.get(k)) for k in THEME_KEYS})


def apply_theme_values(values: dict[str, Any], settings: dict[str, Any] | None = None, persist: bool = True) -> dict[str, Any]:
    dst = APP_SETTINGS if settings is None else settings
    clean = sanitize_theme_values(values)
    dst.update(clean)
    if persist:
        save_settings(dst, immediate=True)
    return clean


def build_theme_payload(name: str, values: dict[str, Any] | None = None) -> dict[str, Any]:
    clean_name = sanitize_theme_name(name) or "Custom"
    clean_vals = sanitize_theme_values(values if values is not None else snapshot_current_theme())
    return {
        "format": THEME_FORMAT,
        "version": THEME_VERSION,
        "name": clean_name,
        "settings": clean_vals,
    }


def parse_theme_payload(raw: Any) -> tuple[str, dict[str, Any]]:
    if not isinstance(raw, dict):
        raise ValueError("Invalid theme JSON object")
    if "settings" in raw and isinstance(raw["settings"], dict):
        if raw.get("format") not in (None, THEME_FORMAT):
            raise ValueError("Unsupported theme format")
        vals = sanitize_theme_values(raw["settings"])
        name = sanitize_theme_name(str(raw.get("name") or "Imported")) or "Imported"
    else:
        vals = sanitize_theme_values(raw)
        name = sanitize_theme_name(str(raw.get("name") or "Imported")) or "Imported"
    if not vals:
        raise ValueError("Theme contains no recognized appearance settings")
    return name, vals


def list_themes(themes_dir: str = THEMES_DIR) -> list[dict[str, Any]]:
    if not os.path.isdir(themes_dir):
        return []
    out: list[dict[str, Any]] = []
    for fname in sorted(os.listdir(themes_dir)):
        if not fname.endswith(".json"):
            continue
        path = os.path.join(themes_dir, fname)
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            name, vals = parse_theme_payload(data)
            out.append({"name": name, "path": path, "filename": fname, "settings": vals})
        except Exception:
            continue
    return out


def save_theme(name: str, values: dict[str, Any] | None = None, themes_dir: str = THEMES_DIR, overwrite_path: str | None = None) -> dict[str, Any]:
    os.makedirs(themes_dir, exist_ok=True)
    payload = build_theme_payload(name, values)
    if overwrite_path and os.path.dirname(os.path.abspath(overwrite_path)) == os.path.abspath(themes_dir):
        path = overwrite_path
    else:
        base_fn = _slug_filename(payload["name"])
        path = os.path.join(themes_dir, base_fn)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)
    return {"name": payload["name"], "path": path, "filename": os.path.basename(path), "settings": payload["settings"]}


def rename_theme(path: str, new_name: str, themes_dir: str = THEMES_DIR) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        _old_name, vals = parse_theme_payload(json.load(f))
    saved = save_theme(new_name, vals, themes_dir=themes_dir, overwrite_path=path)
    return saved


def delete_theme(path: str) -> bool:
    try:
        os.remove(path)
        return True
    except OSError:
        return False


def export_theme_file(dest_path: str, name: str, values: dict[str, Any] | None = None) -> str:
    payload = build_theme_payload(name, values)
    if not dest_path.endswith(".json"):
        dest_path = dest_path + ".kava.json"
    os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
    tmp = dest_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    os.replace(tmp, dest_path)
    return dest_path


def import_theme_file(src_path: str, themes_dir: str = THEMES_DIR) -> dict[str, Any]:
    with open(src_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    name, vals = parse_theme_payload(data)
    existing = {t["name"].lower() for t in list_themes(themes_dir)}
    final_name = name
    idx = 2
    while final_name.lower() in existing:
        final_name = f"{name} {idx}"
        idx += 1
    return save_theme(final_name, vals, themes_dir=themes_dir)


class ThemeHistory:
    def __init__(self, limit: int = 40) -> None:
        self._limit = max(5, int(limit))
        self._undo: list[dict[str, Any]] = []
        self._redo: list[dict[str, Any]] = []

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def push(self, snapshot: dict[str, Any]) -> None:
        snap = dict(snapshot)
        if self._undo and self._undo[-1] == snap:
            return
        self._undo.append(snap)
        if len(self._undo) > self._limit:
            self._undo = self._undo[-self._limit :]
        self._redo.clear()

    def undo(self, current: dict[str, Any]) -> dict[str, Any] | None:
        if not self._undo:
            return None
        self._redo.append(dict(current))
        return self._undo.pop()

    def redo(self, current: dict[str, Any]) -> dict[str, Any] | None:
        if not self._redo:
            return None
        self._undo.append(dict(current))
        return self._redo.pop()
