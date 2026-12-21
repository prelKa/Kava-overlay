from __future__ import annotations

import re
import time
import urllib.request
from typing import Callable

try:
    from gi.repository import Gio, GLib
except ImportError:
    Gio = None  # type: ignore[assignment]
    GLib = None  # type: ignore[assignment]

from .config import MPRIS_PATH, MPRIS_PLAYER_IFACE, SPOTIFY_BUS, log

MPRIS_PREFIX = "org.mpris.MediaPlayer2."
_IGNORED_MPRIS = {"org.mpris.MediaPlayer2.playerctld"}


def normalize_player_hint(bus_name: str) -> str:
    if not bus_name or not bus_name.startswith(MPRIS_PREFIX):
        return ""
    raw = bus_name[len(MPRIS_PREFIX) :]
    raw = re.sub(r"\.instance\d+.*$", "", raw)
    raw = raw.split(".", 1)[0]
    return raw.lower().strip()


_YT_JUNK_RE = re.compile(
    r"\s*[\(\[](?:official\s*(?:music\s*)?video|official\s*audio|lyric(?:s)?\s*video|visualizer|audio|video|hd|4k|hq|mv|lyrics?)[\)\]]\s*",
    re.IGNORECASE,
)


def normalize_mpris_artist_title(artist: str, title: str, track_id: str) -> tuple[str, str]:
    a = (artist or "").strip()
    t = (title or "").strip()
    if not t or "spotify" in str(track_id or "").lower():
        return a, t
    cleaned = _YT_JUNK_RE.sub(" ", t).strip()
    m = re.match(r"^(.+?)\s+(?:[-–—])\s+(.+)$", cleaned)
    if m:
        left = m.group(1).strip()
        right = m.group(2).strip()
        if len(left) >= 2 and len(right) >= 1:
            return left, right
    return a, cleaned or t


def detect_persona_mode(artist: str, title: str, album: str) -> str | None:
    s = f"{artist} {title} {album}".lower()
    if (
        re.search(r"persona\s*5|persona5|\bp5[rstx]?\b", s)
        or (("atlus" in s or "アトラス" in s or "meguro" in s) and any(k in s for k in ("royal", "strikers", "tactica")))
        or any(
            k in s
            for k in (
                "wake up, get up, get out there",
                "last surprise",
                "life will change",
                "rivers in the desert",
                "beneath the mask",
                "colors flying high",
                "whims of fate",
                "throw away your mask",
            )
        )
    ):
        return "p5_cut"
    if (
        re.search(r"persona\s*3|persona3|\bp3[rpf]?\b|p3\s*fes", s)
        or (("atlus" in s or "アトラス" in s or "meguro" in s or "lotus juice" in s) and "reload" in s)
        or any(
            k in s
            for k in (
                "azumi takahashi",
                "burn my dread",
                "mass destruction",
                "color your night",
                "full moon full life",
                "it's going down now",
                "iwatodai",
                "paulownia mall",
                "tartarus",
            )
        )
    ):
        return "p3_wipe"
    return None


def fetch_track_year(meta: dict, track_id: str) -> str:
    created = str(meta.get("xesam:contentCreated") or "")
    m = re.match(r"(\d{4})", created.strip())
    if m:
        return m.group(1)
    url = str(meta.get("xesam:url") or "")
    if not url.startswith("https://open.spotify.com/track/") and "/com/spotify/track/" in str(track_id):
        tid = str(track_id).rsplit("/", 1)[-1]
        if tid:
            url = f"https://open.spotify.com/track/{tid}"
    if not url.startswith("https://open.spotify.com/track/"):
        return ""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            html = resp.read(160000).decode("utf-8", "ignore")
        m2 = re.search(r'music:release_date"[^>]*content="(\d{4})', html)
        if m2:
            return m2.group(1)
    except Exception as exc:
        log.debug("Track year lookup failed for %s: %s", track_id, exc)
    return ""


class SpotifyWatcher:

    def __init__(
        self,
        on_status: Callable[[bool], None],
        on_metadata: Callable[[dict], None],
        on_seek: Callable[[float], None],
        on_vanished: Callable[[], None],
    ) -> None:
        self._on_status = on_status
        self._on_metadata = on_metadata
        self._on_seek = on_seek
        self._on_vanished = on_vanished

        if Gio is None or GLib is None:
            raise RuntimeError("PyGObject (gi.repository.Gio/GLib) is required for SpotifyWatcher")
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.active_bus = ""
        self._owner_to_bus: dict[str, str] = {}
        self.playing = False
        self.pos_sec = 0.0
        self.pos_updated_at = time.monotonic()
        self.current_track_id = ""
        self._last_polled_raw: float | None = None
        self._pos_is_coarse = False
        self._subs: list[int] = []

        self._subs.append(
            self.bus.signal_subscribe(
                "org.freedesktop.DBus",
                "org.freedesktop.DBus",
                "NameOwnerChanged",
                "/org/freedesktop/DBus",
                None,
                Gio.DBusSignalFlags.NONE,
                self._handle_name_owner_changed,
            )
        )
        self._subs.append(
            self.bus.signal_subscribe(
                None,
                "org.freedesktop.DBus.Properties",
                "PropertiesChanged",
                MPRIS_PATH,
                MPRIS_PLAYER_IFACE,
                Gio.DBusSignalFlags.NONE,
                self._handle_props_changed,
            )
        )
        self._subs.append(
            self.bus.signal_subscribe(
                None,
                MPRIS_PLAYER_IFACE,
                "Seeked",
                MPRIS_PATH,
                None,
                Gio.DBusSignalFlags.NONE,
                self._handle_seeked,
            )
        )

    @property
    def active_player_hint(self) -> str:
        return normalize_player_hint(self.active_bus)

    def _list_mpris_buses(self) -> list[str]:
        try:
            res = self.bus.call_sync(
                "org.freedesktop.DBus",
                "/org/freedesktop/DBus",
                "org.freedesktop.DBus",
                "ListNames",
                None,
                GLib.VariantType("(as)"),
                Gio.DBusCallFlags.NONE,
                500,
                None,
            )
            names = res.unpack()[0]
            return [n for n in names if n.startswith(MPRIS_PREFIX) and n not in _IGNORED_MPRIS]
        except Exception as exc:
            log.debug("D-Bus ListNames failed: %s", exc)
            return []

    def _get_name_owner(self, bus_name: str) -> str:
        try:
            res = self.bus.call_sync(
                "org.freedesktop.DBus",
                "/org/freedesktop/DBus",
                "org.freedesktop.DBus",
                "GetNameOwner",
                GLib.Variant("(s)", (bus_name,)),
                GLib.VariantType("(s)"),
                Gio.DBusCallFlags.NONE,
                300,
                None,
            )
            return str(res.unpack()[0])
        except Exception:
            return ""

    def _get_player_status(self, bus_name: str) -> str:
        try:
            res = self.bus.call_sync(
                bus_name,
                MPRIS_PATH,
                "org.freedesktop.DBus.Properties",
                "Get",
                GLib.Variant("(ss)", (MPRIS_PLAYER_IFACE, "PlaybackStatus")),
                GLib.VariantType("(v)"),
                Gio.DBusCallFlags.NONE,
                300,
                None,
            )
            return str(res.unpack()[0])
        except Exception:
            return ""

    def _sync_owners(self, buses: list[str]) -> None:
        mapping: dict[str, str] = {}
        for b in buses:
            owner = self._get_name_owner(b)
            if owner:
                mapping[owner] = b
        self._owner_to_bus = mapping

    def _pick_active_bus(self, buses: list[str]) -> str:
        if not buses:
            return ""
        playing_buses = [b for b in buses if self._get_player_status(b) == "Playing"]
        if playing_buses:
            if SPOTIFY_BUS in playing_buses:
                return SPOTIFY_BUS
            if self.active_bus in playing_buses:
                return self.active_bus
            return playing_buses[0]
        if SPOTIFY_BUS in buses:
            return SPOTIFY_BUS
        if self.active_bus in buses:
            return self.active_bus
        return buses[0]

    def current_position(self, now: float | None = None) -> float:
        if not self.playing:
            return self.pos_sec
        t = time.monotonic() if now is None else now
        return max(0.0, self.pos_sec + (t - self.pos_updated_at))

    def _handle_name_owner_changed(self, _conn, _sender, _path, _iface, _sig, params) -> None:
        name, old_owner, new_owner = params.unpack()
        if not name.startswith(MPRIS_PREFIX) or name in _IGNORED_MPRIS:
            return
        if old_owner and self._owner_to_bus.get(old_owner) == name:
            self._owner_to_bus.pop(old_owner, None)
        if new_owner:
            self._owner_to_bus[new_owner] = name
            if not self.active_bus or (not self.playing and name == SPOTIFY_BUS):
                self.refresh_state()
        elif name == self.active_bus:
            self.active_bus = ""
            self.refresh_state()

    def _handle_seeked(self, _conn, sender, _path, _iface, _sig, params) -> None:
        bus_name = self._owner_to_bus.get(sender or "", "")
        if not bus_name or bus_name != self.active_bus:
            return
        pos_us = params.unpack()[0]
        self.pos_sec = max(0.0, pos_us / 1_000_000.0)
        self.pos_updated_at = time.monotonic()
        self._last_polled_raw = self.pos_sec
        self._on_seek(self.pos_sec)

    def _handle_props_changed(self, _conn, sender, _path, _iface, _sig, params) -> None:
        bus_name = self._owner_to_bus.get(sender or "", "")
        if not bus_name:
            buses = self._list_mpris_buses()
            self._sync_owners(buses)
            bus_name = self._owner_to_bus.get(sender or "", "")
        if not bus_name:
            return

        _iface_name, changed, _invalidated = params.unpack()
        status_val = changed.get("PlaybackStatus")

        # Switch automatically when another MPRIS player starts playing while current is idle
        if bus_name != self.active_bus:
            if status_val == "Playing" and (not self.playing or bus_name == SPOTIFY_BUS):
                self.refresh_state(target_bus=bus_name)
            return

        if "PlaybackStatus" in changed:
            was_playing = self.playing
            now = time.monotonic()
            if was_playing:
                self.pos_sec = self.current_position(now)
            self.pos_updated_at = now
            self.playing = status_val == "Playing"
            if not self.playing:
                buses = self._list_mpris_buses()
                self._sync_owners(buses)
                alt = self._pick_active_bus(buses)
                if alt and alt != self.active_bus and self._get_player_status(alt) == "Playing":
                    self.refresh_state(target_bus=alt)
                    return
            self._on_status(self.playing)
            if self.playing:
                self.poll_position()
        if "Metadata" in changed:
            self._on_metadata(changed["Metadata"])

    def poll_position(self) -> None:
        if not self.active_bus:
            return
        try:
            self.bus.call(
                self.active_bus,
                MPRIS_PATH,
                "org.freedesktop.DBus.Properties",
                "Get",
                GLib.Variant("(ss)", (MPRIS_PLAYER_IFACE, "Position")),
                GLib.VariantType("(v)"),
                Gio.DBusCallFlags.NONE,
                300,
                None,
                self._on_position_polled,
            )
        except Exception as exc:
            log.debug("MPRIS position poll failed: %s", exc)

    def _on_position_polled(self, bus, res) -> None:
        try:
            val = bus.call_finish(res)
            polled = max(0.0, val.unpack()[0] / 1_000_000.0)
            now = time.monotonic()
            predicted = self.current_position(now)
            drift = polled - predicted

            is_spotify = self.active_bus == SPOTIFY_BUS
            if not is_spotify:
                prev_raw = self._last_polled_raw
                # Browsers like Firefox quantize MPRIS Position to whole seconds (e.g. 73.0, 74.0)
                if (
                    abs(polled - round(polled)) < 1e-4
                    or (prev_raw is not None and abs(polled - prev_raw) < 1e-4 and self.playing)
                ):
                    self._pos_is_coarse = True
                if self._pos_is_coarse and self.playing:
                    changed = prev_raw is None or abs(polled - prev_raw) >= 0.01
                    self._last_polled_raw = polled
                    if abs(drift) > 1.8:
                        # Real seek or track change
                        self.pos_sec = polled
                        self.pos_updated_at = now
                    elif changed:
                        # When integer second flips upward, gently pull toward it (never rubberband back)
                        if abs(drift) <= 1.25:
                            self.pos_sec = predicted + drift * 0.25
                            self.pos_updated_at = now
                    return
                self._last_polled_raw = polled

            if abs(drift) > 0.08 or not self.playing:
                self.pos_sec = polled
            else:
                self.pos_sec = predicted + drift * 0.28
            self.pos_updated_at = now
        except Exception:
            pass

    def refresh_state(self, target_bus: str | None = None) -> None:
        buses = self._list_mpris_buses()
        self._sync_owners(buses)
        chosen = target_bus if (target_bus and target_bus in buses) else self._pick_active_bus(buses)
        if not chosen:
            self.active_bus = ""
            self.playing = False
            self._last_polled_raw = None
            self._pos_is_coarse = False
            self._on_vanished()
            return
        switched = chosen != self.active_bus
        self.active_bus = chosen
        if switched:
            self._last_polled_raw = None
            self._pos_is_coarse = False
            log.info("Active MPRIS player: %s", self.active_bus)
        try:
            res = self.bus.call_sync(
                chosen,
                MPRIS_PATH,
                "org.freedesktop.DBus.Properties",
                "GetAll",
                GLib.Variant("(s)", (MPRIS_PLAYER_IFACE,)),
                GLib.VariantType("(a{sv})"),
                Gio.DBusCallFlags.NONE,
                1000,
                None,
            )
            props = res.unpack()[0]
            if "Position" in props:
                self.pos_sec = max(0.0, props["Position"] / 1_000_000.0)
                self.pos_updated_at = time.monotonic()
            if "PlaybackStatus" in props:
                self.playing = props["PlaybackStatus"] == "Playing"
                self._on_status(self.playing)
            if "Metadata" in props:
                self._on_metadata(props["Metadata"])
        except Exception:
            self.active_bus = ""
            self.playing = False
            self._on_vanished()

    def media_control(self, action: str) -> None:
        if not self.active_bus:
            return
        method = {"prev": "Previous", "play_pause": "PlayPause", "next": "Next"}.get(action)
        if not method:
            return
        if action == "play_pause":
            now = time.monotonic()
            if self.playing:
                self.pos_sec = self.current_position(now)
            self.pos_updated_at = now
            self.playing = not self.playing
        try:
            self.bus.call(
                self.active_bus,
                MPRIS_PATH,
                MPRIS_PLAYER_IFACE,
                method,
                None,
                None,
                Gio.DBusCallFlags.NONE,
                500,
                None,
                None,
            )
        except Exception as exc:
            log.debug("MPRIS %s failed: %s", method, exc)

    def seek_to_sec(self, sec: float) -> None:
        if not self.active_bus or not self.current_track_id or not str(self.current_track_id).startswith("/"):
            return
        pos_s = max(0.0, float(sec))
        pos_us = int(pos_s * 1_000_000)
        try:
            self.bus.call(
                self.active_bus,
                MPRIS_PATH,
                MPRIS_PLAYER_IFACE,
                "SetPosition",
                GLib.Variant("(ox)", (self.current_track_id, pos_us)),
                None,
                Gio.DBusCallFlags.NONE,
                1000,
                None,
                None,
            )
            self.pos_sec = pos_s
            self.pos_updated_at = time.monotonic()
            self._on_seek(pos_s)
        except Exception as exc:
            log.debug("MPRIS SetPosition failed: %s", exc)
