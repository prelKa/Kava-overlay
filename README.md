# Kava-overlay

Оверлей для Spotify на Wayland: синхронная лирика сверху экрана, прозрачный визуализатор Cava, смена обоев под цвета обложки трека и живые Doki-темы для VSCodium / VS Code.

Работает только на **Linux (Wayland)** (KDE Plasma, Hyprland, Sway, GNOME). На Windows не поддерживается.

## Возможности
- Текст песен поверх или на рабочем столе (пословные тайминги через SpicyLyrics / LyricsPlus + официальный Spotify API по `sp_dc` + запасной поиск в LRCLIB и автоподстройка по вокалу).
- Анимация пауз (три точки), плавный прогресс, свечение слов, клик по строкам для перемотки и кнопки управления плеером.
- Встроенные настройки прямо в пилюле: сдвиг тайминга, плавность, свечение, режимы эквалайзера, обои и стиль.
- Эквалайзер Cava внизу экрана (столбики, волна, капсулы, точки) с поддержкой нескольких мониторов.
- Смена обоев под палитру обложки (слайд, зум, фейд, переходы в стиле P3 / P5).
- Автоматическая смена тёмных Doki-тем, стикеров, обоев и встроенного эквалайзера в **VSCodium** и **VS Code** (`cava-ide-setup`).

## Зависимости
- Fedora / Bazzite: `sudo dnf install cava python3-gobject gtk-layer-shell pulseaudio-utils`
- Arch: `sudo pacman -S cava python3-gobject gtk-layer-shell libpulse`
- Ubuntu / Debian: `sudo apt install cava python3-gi gir1.2-gtklayershell-0.1 pulseaudio-utils`
- Для обоев: `plasma-apply-wallpaperimage` (KDE), `swww` (Hyprland/Sway) или `gsettings` (GNOME).

## Установка
```bash
git clone https://github.com/prelKa/Kava-overlay.git
cd Kava-overlay
chmod +x install.sh
./install.sh
```

## Использование
- ЛКМ по пилюле — раскрыть / свернуть текст.
- ПКМ по пилюле (или иконка `⚙`) — настройки.
- Добавить обои:
  ```bash
  cava-wallpapers add ~/Downloads/wallpapers/
  cava-wallpapers index
  cava-wallpapers list
  ```
