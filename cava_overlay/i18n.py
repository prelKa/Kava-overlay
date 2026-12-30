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
    "show_dots": ("Анимация ожидания", "Idle animation"),
    "on_top": ("Поверх окон", "Always on top"),
    "word_sync": ("Пословно", "Word-sync"),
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
    # Theme editor
    "themes": ("Темы", "Themes"),
    "tab_look": ("Вид", "Look"),
    "tab_font": ("Текст", "Text"),
    "tab_sync": ("Синхр.", "Sync"),
    "border_width": ("Обводка", "Border width"),
    "border_alpha": ("Ярк. обводки", "Border opacity"),
    "border_auto": ("Авто", "Auto"),
    "border_custom": ("Свой", "Custom"),
    "border_hue": ("Цвет обводки", "Border hue"),
    "font_label": ("Шрифт", "Font"),
    "font_default": ("По умолчанию", "Default"),
    "font_pick": ("Выбрать…", "Choose…"),
    "font_size": ("Размер текста", "Font size"),
    "eq_color_cover": ("Обложка", "Cover"),
    "eq_color_custom": ("Свой цвет", "Custom"),
    "eq_hue": ("Цвет EQ", "EQ hue"),
    "eq_alpha": ("Прозрачность EQ", "EQ opacity"),
    "save_theme": ("+ Сохранить тему", "+ Save theme"),
    "import_theme": ("Импорт", "Import"),
    "export_theme": ("Экспорт", "Export"),
    "before_after_on": ("Показать «После»", "Show After"),
    "before_after_off": ("До / После", "Before / After"),
    "no_themes": ("Пока нет сохранённых тем", "No saved themes yet"),
    "theme_name_prompt": ("Название темы", "Theme name"),
    "theme_rename": ("Переименовать", "Rename"),
    "theme_saved": ("Сохранено", "Saved"),
    "theme_imported": ("Импортировано", "Imported"),
    "theme_exported": ("Экспортировано", "Exported"),
    "theme_error": ("Ошибка файла", "Invalid file"),
    "choose_theme_file": ("Выбрать файл темы", "Choose theme file"),
    "save_theme_file": ("Сохранить тему", "Save theme file"),
    "choose_font": ("Выбрать шрифт", "Choose font"),
    "open_layout_editor": ("Открыть редактор макета", "Open layout editor"),
    "show_pill": ("Пилюля", "Pill"),
    "show_sec_eq": ("Второй экран", "2nd monitor"),
    # Pill sync studio & UX
    "auto_sync": ("Автосинхр.", "Auto-sync"),
    "tap_line_sync": ("Сейчас эта строка!", "Sing line now!"),
    "tap_line_target": ("Поймай: «{line}»", "Tap on: \"{line}\""),
    "sync_locked_msg": ("Синхронизация: {val}", "Sync locked: {val}"),
    "src_switch": ("Источник ({n})", "Source ({n})"),
    "apply_global_sync": ("В глобал.", "Make global"),
    "global_sync_saved": ("Глоб. задержка: {val}", "Global offset: {val}"),
    "sync_btn": ("Синхр", "Sync"),
    "sync_tap_hint": ("Поймать", "Sync here"),
    "romanize": ("Романизация", "Romanization"),
    "rom_off": ("Выкл", "Off"),
    "rom_sub": ("Под строкой", "Subtitle"),
    "rom_replace": ("Вместо", "Replace"),
    "wait_style": ("Стиль ожидания", "Waiting style"),
    "wait_auto": ("Авто", "Auto"),
    "wait_dots": ("Точки", "Dots"),
    "wait_wave": ("Волна", "Wave"),
    "wait_bars": ("Спектр", "Spectrum"),
    "wait_orb": ("Орбита", "Orbit"),
    "wait_morph": ("Форма при ожидании", "Waiting shape"),
    "morph_breath": ("Дыхание", "Breath"),
    "morph_liquid": ("Капля", "Liquid"),
    "morph_beat": ("В такт", "Beat"),
    "morph_steady": ("Ровно", "Steady"),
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
