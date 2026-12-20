from __future__ import annotations

import os

from .config import APP_SETTINGS

_STRINGS: dict[str, tuple[str, str]] = {
    # Source & meta labels
    "src_word": ("пословно", "word-sync"),
    "src_tempo": ("темп", "tempo"),
    "src_plain": ("Без тайминга", "Unsynced"),
    "src_auto": ("авто", "auto"),
    "ms_unit": ("мс", "ms"),
    "choose_wallpaper": ("Выбрать обои", "Choose wallpaper"),
    "images": ("Изображения", "Images"),
    "searching_lyrics": ("Поиск текста…", "Searching lyrics…"),
    "no_lyrics": ("Без текста", "No lyrics"),
    # Settings tabs & footer
    "tab_lyrics": ("Лирика", "Lyrics"),
    "tab_wp": ("Обои", "Wallpapers"),
    "btn_reset": ("Сброс", "Reset"),
    "btn_reload": ("Обновить", "Reload"),
    "btn_layout": ("Макет", "Layout"),
    "btn_done": ("Готово", "Done"),
    "no_wallpapers": ("Нет обоев в папке", "No wallpapers found"),
    # Wallpaper transition modes
    "wp_random": ("Авто", "Auto"),
    "wp_parallax": ("Слайд", "Slide"),
    "wp_parallax_up": ("Вверх", "Up"),
    "wp_keynote_zoom": ("Зум", "Zoom"),
    "wp_fade": ("Фейд", "Fade"),
    "wp_duration": ("Длительность", "Duration"),
    "wp_enabled": ("Смена обоев под трек", "Track wallpapers"),
    # IDE tab
    "ide_eq_opacity": ("Прозрачность EQ", "EQ opacity"),
    "ide_eq_height": ("Высота EQ", "EQ height"),
    "ide_sticker_size": ("Размер стикера", "Sticker size"),
    "ide_theme": ("Тема {label}", "{label} theme"),
    "ide_eq": ("Эквалайзер в IDE", "EQ in IDE"),
    "ide_sticker": ("Стикер", "Sticker"),
    "ide_wp": ("Обои в IDE", "IDE wallpaper"),
    # Lyrics tab
    "sync_offset": ("Синхронизация", "Sync offset"),
    "smoothness": ("Плавность", "Smoothness"),
    "word_swell": ("Пульс слов", "Word pulse"),
    "glow": ("Свечение", "Glow"),
    "show_dots": ("Точки", "Dots"),
    "on_top": ("Поверх окон", "Always on top"),
    "pseudo_karaoke": ("Псевдо-караоке", "Pseudo-karaoke"),
    # Layout editor toolbar & headers
    "mon_short": ("Мон {n}", "Mon {n}"),
    "grid": ("Сетка", "Grid"),
    "back": ("← Назад", "← Back"),
    "pill_style_title": ("Стиль пилюли", "Pill style"),
    "eq_style_title": ("Стиль эквалайзера", "EQ style"),
    "pill": ("Пилюля", "Pill"),
    "eq": ("Эквалайзер", "Equalizer"),
    "style_row": ("Стиль · {label}", "Style · {label}"),
    "pick": ("Выбрать ▸", "Choose ▸"),
    "sample_line": ("Пример строки текста", "Sample lyric line"),
    # Layout editor sliders & toggles
    "opacity": ("Прозрачность", "Opacity"),
    "radius": ("Радиус углов", "Corner radius"),
    "scale": ("Масштаб", "Scale"),
    "width": ("Ширина", "Width"),
    "thickness": ("Толщина", "Thickness"),
    "height": ("Высота", "Height"),
    "length": ("Длина", "Length"),
    "bars": ("Полосы", "Bars"),
    "gap": ("Промежуток", "Gap"),
    "custom_hue": ("Цвет фона", "Background hue"),
    "custom_luma": ("Яркость фона", "Background brightness"),
    "custom_text": ("Цвет текста", "Text color"),
    "mini_wave": ("Мини-волна", "Mini wave"),
    "show_on_mon": ("Показывать на Мон {n}", "Show on Mon {n}"),
    "show_eq": ("Показывать EQ", "Show EQ"),
    "custom_configure": ("Свой · Настроить ▸", "Custom · Tune ▸"),
    "my_presets": ("Мои варианты", "My presets"),
    "save_preset": ("+ Сохранить текущий", "+ Save current"),
    "preset_name": ("Вариант {n}", "Preset {n}"),
    # Pill styles
    "ps_glass": ("Стекло", "Glass"),
    "ps_neon": ("Неон", "Neon"),
    "ps_minimal": ("Минимал", "Minimal"),
    "ps_oled": ("OLED", "OLED"),
    "ps_aurora": ("Аврора", "Aurora"),
    "ps_outline": ("Контур", "Outline"),
    "ps_custom": ("Свой", "Custom"),
    "ps_paper": ("Бумага", "Paper"),
    "ps_kraft": ("Крафт", "Kraft"),
    "ps_frost": ("Лёд", "Frost"),
    "ps_crt": ("CRT", "CRT"),
    # EQ styles
    "eq_bars": ("Столбики", "Bars"),
    "eq_wave": ("Волна", "Wave"),
    "eq_capsules": ("Капсулы", "Capsules"),
    "eq_dots": ("Точки", "Dots"),
    "eq_mirror": ("Зеркало", "Mirror"),
    "eq_line": ("Линия", "Line"),
    "eq_led": ("Сегменты", "LED"),
    "eq_ribbon": ("Ленты", "Ribbon"),
    "eq_peaks": ("Пики", "Peaks"),
    "eq_blocks": ("Кирпичи", "Blocks"),
    # EQ edges
    "edge_bottom": ("Низ", "Bottom"),
    "edge_top": ("Верх", "Top"),
    "edge_left": ("Лево", "Left"),
    "edge_right": ("Право", "Right"),
}


def default_lang() -> str:
    loc = (os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or "").lower()
    return "ru" if loc.startswith("ru") else "en"


def get_lang() -> str:
    val = str(APP_SETTINGS.get("language") or "").strip().lower()
    if val in ("ru", "en"):
        return val
    return default_lang()


def tr(key: str, **kwargs) -> str:
    pair = _STRINGS.get(key)
    if pair is None:
        return key
    text = pair[1] if get_lang() == "en" else pair[0]
    return text.format(**kwargs) if kwargs else text
