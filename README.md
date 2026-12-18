# cava-overlay

Оверлей для Spotify на Wayland: синхронная лирика сверху экрана, прозрачный визуализатор Cava и смена обоев под цвета обложки трека.

Работает только на **Linux (Wayland)** (KDE Plasma, Hyprland, Sway, GNOME). На Windows не поддерживается.

## Возможности
- Текст песен поверх или на рабочем столе (пословные тайминги через LyricsPlus + запасной поиск в LRCLIB, опционально ключ Spicy Lyrics API).
- Анимация пауз (три точки), плавный прогресс и свечение слов.
- Встроенные настройки прямо в пилюле: сдвиг тайминга, плавность, свечение, режимы эквалайзера и переходы обоев.
- Эквалайзер Cava внизу экрана (столбики, волна, капсулы, точки) с поддержкой нескольких мониторов.
- Смена обоев под палитру обложки (слайд, зум, фейд, переходы в стиле P3 / P5).

## Зависимости
- Fedora / Bazzite: `sudo dnf install cava python3-gobject gtk-layer-shell pulseaudio-utils`
- Arch: `sudo pacman -S cava python3-gobject gtk-layer-shell libpulse`
- Ubuntu / Debian: `sudo apt install cava python3-gi gir1.2-gtklayershell-0.1 pulseaudio-utils`
- Для обоев: `plasma-apply-wallpaperimage` (KDE), `swww` (Hyprland/Sway) или `gsettings` (GNOME).

## Установка
```bash
git clone <url>
cd cava-overlay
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
