# Kava-overlay

[Русский](README.md) | [English](README.en.md)

Музыкальный оверлей для Linux (Wayland): плавающие тексты песен для Spotify и других MPRIS-плееров, эквалайзер Cava, смена обоев под обложку трека и живые Doki-темы в VSCodium / VS Code.

Делал для себя на Bazzite с KDE Plasma 6 Wayland и PipeWire. Работает без авторизации в Spotify.

https://github.com/user-attachments/assets/28458067-6051-4c92-8ab0-3729f649dae0

## Что есть

- Поддержка Spotify и любых MPRIS-плееров (браузеры с YouTube Music / SoundCloud, VLC, mpv и др.) с изолированным захватом звука в PipeWire
- Построчные и пословные тексты песен (Spotify, BetterLyrics, LyricsPlus, LRCLIB, SpicyLyrics с ключом)
- 10 стилей эквалайзера с привязкой к любому краю экрана (`bottom`, `top`, `left`, `right`)
- Отдельный визуальный редактор макета и тем (`Макет`): свой шрифт и размер, обводка, цвет EQ, Undo/Redo, «До / После», сохранение и экспорт/импорт тем в `*.kava.json`
- Несколько мониторов
- Автоматическая смена обоев под цвета обложки
- Живой переключатель языка `RU / EN`
- Интеграция тем с VS Code / VSCodium (ставится только по флагу `--with-ide`)

## Зависимости

`python3`, `cava`, `pactl`, `pw-link`, `PyGObject` (`Gtk 3.0`, `Pango`, `cairo`), `gtk-layer-shell`.

```bash
# Fedora
sudo dnf install cava python3-gobject python3-cairo gtk-layer-shell pulseaudio-utils pipewire-utils

# Bazzite (rpm-ostree + перезагрузка)
rpm-ostree install cava python3-gobject python3-cairo gtk-layer-shell pulseaudio-utils pipewire-utils
systemctl reboot
```

*(Команды для Arch и Ubuntu/Debian есть в самом `install.sh`.)*

## Установка

```bash
git clone https://github.com/prelKa/Kava-overlay.git
cd Kava-overlay
./install.sh
```

Запускай **без `sudo`** (если права потерялись при распаковке архива — используй `bash install.sh`). Если не хватает пакетов на Fedora/Arch/Ubuntu/Debian, установщик сам покажет команду и предложит поставить их.

По умолчанию установщик не трогает VS Code / VSCodium. Если нужна синхронизация тем в редакторе:

```bash
./install.sh --with-ide
# для системной установки IDE:
sudo ~/.local/bin/cava-ide-setup
```

После патча перезапусти редактор. При обновлении VSCodium / VS Code патч нужно применить заново.

## Удаление

```bash
./uninstall.sh
```

Остановит сервис, удалит файлы и попробует откатить `workbench.html` в IDE из `.bak`. Если IDE патчилась через `sudo`, сначала выполни `sudo ~/.local/bin/cava-ide-setup --restore`. Чтобы удалить и настройки в `~/.config/cava-overlay`, добавь `--purge`.

## Управление

- ЛКМ по пилюле — раскрыть / свернуть карточку текста, клик по строке — перемотка
- ПКМ по пилюле (или шестерёнка) — вкладки `Макет` (быстрый доступ и стили), `Обои` (с `RU / EN`) и `VSCodium / VS Code`
- В редакторе макета (`Открыть редактор макета` / `Темы` / `Шрифт` / `Синхр.`): ПКМ по пилюле или эквалайзеру — настройки блока, `Ctrl+Z` / `Ctrl+Shift+Z` — Undo/Redo, `Esc` — выход
- `Ctrl` + колёсико мыши по пилюле — ручной сдвиг синхронизации для текущего трека (`±50 мс`)

Обои:

```bash
cava-wallpapers add ~/Downloads/wallpapers/
cava-wallpapers index
cava-wallpapers list
```

## Ограничения

- Нужен Wayland с `wlr-layer-shell` (проверялось на KDE Plasma 6). В GNOME позиционирование оверлея работать не будет, на X11 и Windows не работает.
- Автоподстройка сдвига работает только на построчных сторонних источниках (`−300 мс … +80 мс`, после пауз от `4 с`); для пословных и `spotify-line` она отключена.
- После перезапуска `plasmashell` верхняя панель может перекрыть оверлей — помогает `systemctl --user restart cava-overlay.service`.

## Опционально: `sp_dc` от Spotify

Без него всё и так работает через BetterLyrics, LyricsPlus и LRCLIB. Если нужны официальные построчные тайминги Spotify (`color-lyrics`, внутренний веб-эндпоинт, не публичный API) и выравнивание остальных источников по нему:

1. На `https://open.spotify.com` открой DevTools (`F12`) → `Application → Cookies` (в Firefox `Storage → Cookies`) и скопируй `sp_dc`.
2. Сохрани его в `~/.config/cava-overlay/secrets.json`:

```bash
mkdir -p ~/.config/cava-overlay
cat > ~/.config/cava-overlay/secrets.json << 'EOF'
{
  "sp_dc": "ВАШ_SP_DC_ТОКЕН"
}
EOF
chmod 600 ~/.config/cava-overlay/secrets.json
systemctl --user restart cava-overlay.service
```

`sp_dc` — активная cookie твоего аккаунта. Не коммить и не передавай `secrets.json` (он уже в `.gitignore`). Со временем токен истекает и требует обновления.
