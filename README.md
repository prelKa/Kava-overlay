# Kava-overlay

[Русский](README.md) | [English](README.en.md)

Набор скриптов для Linux (Wayland), который собирает в одном месте плавающий оверлей с текстами песен из Spotify, прозрачный аудиовизуализатор Cava, смену обоев под обложку трека и живую синхронизацию Doki-тем в VSCodium / VS Code.

Проект писался под собственную систему (Bazzite, KDE Plasma 6 Wayland, PipeWire, десктопный Spotify).

https://github.com/user-attachments/assets/28458067-6051-4c92-8ab0-3729f649dae0

## Что умеет

- **Оверлей с текстами (`cava-overlay`)**: компактная пилюля сверху экрана, раскрывается по клику (ЛКМ) в карточку со строками, кликом по строке для перемотки, кнопками управления плеером (`Previous`, `Play/Pause`, `Next`), удержанием на паузе и 3-вкладочными настройками (`Лирика`, `Обои`, `VSCodium / VS Code`) с перетягиванием и переключателем языка `RU / EN`. В отдельном визуальном редакторе макета (`ПКМ → Макет`) пилюля и эквалайзер двигаются и настраиваются по отдельности, есть галерея стилей с предпросмотром (`glass`, `neon`, `minimal`, `oled`, `aurora`, `outline` и настраиваемый `custom`), пресеты и переключение между мониторами. Пакет модулей лежит в `cava_overlay/`.
- **Источники текстов**: параллельный опрос пословных источников (`SpicyLyrics` при наличии ключа, `BetterLyrics` TTML, `LyricsPlus`), внутреннего веб-API Spotify `color-lyrics` (не публичный API для разработчиков, при наличии `sp_dc`) и запасного `LRCLIB` (Enhanced LRC и масштабирование таймингов для `slowed` / `sped up` / `nightcore`). При наличии `sp_dc` сторонние тексты автоматически подтягиваются к таймингам Spotify. Есть автоподстройка сдвига по вокальной полосе частот Cava (`−300 мс … +80 мс`, только для построчных сторонних текстов — отключена для пословных и `spotify-line`) и сглаживание обрезанных финальных слов.
- **Визуализатор Cava**: прозрачный эквалайзер с привязкой к любому краю экрана (`bottom`, `top`, `left`, `right`), 10 стилями (`bars`, `wave`, `capsules`, `dots`, `mirror`, `line`, `led`, `ribbon`, `peaks`, `blocks`), плавным появлением/исчезновением и поддержкой нескольких мониторов. Перехватывает только поток Spotify через отдельный PipeWire null-sink (`cava_spotify_tap`).
- **Обои (`cava-wallpapers`)**: индексирует локальную папку с обоями и подбирает фон под палитру и яркость обложки текущего трека.
- **Темы VSCodium / VS Code (`cava-ide-setup` + `doki-live.js`)**: автоматически определяет установленную IDE (VSCodium или VS Code), подбирает тёмную тему из `unthrottled.doki-theme` под цвета обложки и плавно обновляет обои, стикер и встроенный эквалайзер без перезапуска редактора через локальный WebSocket (`127.0.0.1:47891`).

## Зависимости

Для работы нужны: `python3`, `cava`, `pactl`, `pw-link`, `PyGObject` (`Gtk 3.0`, `Pango`, `cairo`) и `gtk-layer-shell`.

### Fedora (обычная)

```bash
sudo dnf install cava python3-gobject gtk-layer-shell pulseaudio-utils pipewire-utils
```

### Bazzite (атомарный образ Fedora)

В Bazzite системный раздел только для чтения, поэтому пакеты для системного `python3` нужно наслоить через `rpm-ostree` и перезагрузиться:

```bash
rpm-ostree install cava python3-gobject gtk-layer-shell pulseaudio-utils pipewire-utils
systemctl reboot
```

*(В `install.sh` также указана команда для Arch Linux, но основная проверка и разработка велись на Bazzite + KDE Plasma 6 Wayland.)*

## Установка

```bash
git clone https://github.com/prelKa/Kava-overlay.git
cd Kava-overlay
chmod +x install.sh
./install.sh
```

Скрипт копирует исполняемые файлы в `~/.local/bin/`, пакет `cava_overlay/` в `~/.local/share/cava-overlay/`, конфиг `cava.conf` и `doki-live.js` в `~/.config/cava-overlay/`, включает `systemd --user` сервис `cava-overlay.service`, индексирует обои и пробует пропатчить VSCodium / VS Code.

Если VSCodium или VS Code установлен в системный каталог (например, `/usr/share/code` или `/usr/share/vscodium`), для патча `workbench.html` и `product.json` понадобятся права root:

```bash
sudo ~/.local/bin/cava-ide-setup
```

После установки перезапустите VSCodium / VS Code.

## Авторизация Spotify через `sp_dc` (опционально)

Без токена оверлей работает через `BetterLyrics`, `LyricsPlus` и `LRCLIB`. Если нужны синхронизированные тексты из внутреннего веб-API Spotify (`color-lyrics`, не публичный API для разработчиков) и выравнивание сторонних текстов под мастер Spotify, можно добавить cookie `sp_dc` из браузера:

1. Откройте `https://open.spotify.com` и войдите в аккаунт.
2. В DevTools (`F12`) откройте `Application -> Cookies -> https://open.spotify.com` (в Firefox: `Storage -> Cookies`) и скопируйте значение `sp_dc`.
3. Создайте файл `~/.config/cava-overlay/secrets.json` с правами только на чтение владельцем:

```bash
mkdir -p ~/.config/cava-overlay
cat > ~/.config/cava-overlay/secrets.json << 'EOF'
{
  "sp_dc": "ВАШ_SP_DC_ТОКЕН"
}
EOF
chmod 600 ~/.config/cava-overlay/secrets.json
```

4. Перезапустите сервис:

```bash
systemctl --user restart cava-overlay.service
```

**Предупреждение о безопасности:** `sp_dc` — это активная сессионная cookie вашего аккаунта Spotify. Не публикуйте `secrets.json`, не добавляйте его в Git и не передавайте третьим лицам (файл уже исключён в `.gitignore`).

## Управление и обои

- ЛКМ по пилюле — раскрыть или свернуть карточку текста.
- ПКМ по пилюле (или иконка шестерёнки) — настройки; кнопка `Макет` открывает визуальный редактор (ПКМ по пилюле или эквалайзеру — настройки выбранного блока, `Esc` — выход).
- `Ctrl` + колёсико мыши по пилюле — сдвинуть синхронизацию текущего трека на `±50 мс` (сохраняется в `~/.config/cava-overlay/sync_offsets.json`).
- Управление локальными обоями:

```bash
cava-wallpapers add ~/Downloads/wallpapers/
cava-wallpapers index
cava-wallpapers list
```

## Известные ограничения

- **Только Wayland с `wlr-layer-shell`**: проверялось на KDE Plasma 6 (Wayland). Смена обоев поддерживается через `plasma-apply-wallpaperimage` (KDE) и `swww`; для `gsettings` (GNOME) поддержка только в части смены обоев, а сам layer-shell оверлей в GNOME без стороннего протокола позиционироваться не будет. На X11 и Windows не работает.
- **Патч IDE**: `cava-ide-setup` модифицирует `workbench.html` и контрольные суммы в `product.json` (с сохранением `.bak` и `.copy`). После обновления VSCodium / VS Code патч нужно применить заново.
- **Построчные тексты Spotify**: внутренний веб-API `color-lyrics` отдаёт только построчные тайминги (`LINE_SYNCED`), а `sp_dc` со временем истекает и требует обновления в `secrets.json` (кроме того, эндпоинт не является публичным API и зависит от актуальных TOTP-параметров веб-плеера).
- **Автоподстройка синхронизации**: работает только на построчных сторонних источниках и опирается на 3 уверенных вступления вокала после пауз (`>= 4 с`); в треках без пауз или со специфической разметкой можно подкрутить сдвиг колёсиком мыши по пилюле (`Ctrl` + scroll) или ползунком в настройках.
- **Перезапуск `plasmashell`**: после рестарта панели KDE верхняя панель может перекрыть слой оверлея — помогает `systemctl --user restart cava-overlay.service`.
