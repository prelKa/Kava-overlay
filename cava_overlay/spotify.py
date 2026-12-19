from __future__ import annotations

import re
import time
import urllib.request
from typing import Callable

from gi.repository import Gio, GLib

from .config import MPRIS_PATH, MPRIS_PLAYER_IFACE, SPOTIFY_BUS, log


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

        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.playing = False
        self.pos_sec = 0.0
        self.pos_updated_at = time.monotonic()
        self.current_track_id = ""
        self._subs: list[int] = []

        self._subs.append(
            self.bus.signal_subscribe(
                "org.freedesktop.DBus",
                "org.freedesktop.DBus",
                "NameOwnerChanged",
                "/org/freedesktop/DBus",
                SPOTIFY_BUS,
                Gio.DBusSignalFlags.NONE,
                self._handle_name_owner_changed,
            )
        )
        self._subs.append(
            self.bus.signal_subscribe(
                SPOTIFY_BUS,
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
                SPOTIFY_BUS,
                MPRIS_PLAYER_IFACE,
                "Seeked",
                MPRIS_PATH,
                None,
                Gio.DBusSignalFlags.NONE,
                self._handle_seeked,
            )
        )

    def current_position(self, now: float | None = None) -> float:
        if not self.playing:
            return self.pos_sec
        t = time.monotonic() if now is None else now
        return max(0.0, self.pos_sec + (t - self.pos_updated_at))

    def _handle_name_owner_changed(self, _conn, _sender, _path, _iface, _sig, params) -> None:
        _name, _old_owner, new_owner = params.unpack()
        if new_owner:
            self.refresh_state()
        else:
            self.playing = False
            self._on_vanished()

    def _handle_seeked(self, _conn, _sender, _path, _iface, _sig, params) -> None:
        pos_us = params.unpack()[0]
        self.pos_sec = max(0.0, pos_us / 1_000_000.0)
        self.pos_updated_at = time.monotonic()
        self._on_seek(self.pos_sec)

    def _handle_props_changed(self, _conn, _sender, _path, _iface, _sig, params) -> None:
        _iface_name, changed, _invalidated = params.unpack()
        if "PlaybackStatus" in changed:
            was_playing = self.playing
            now = time.monotonic()
            if was_playing:
                self.pos_sec = self.current_position(now)
            self.pos_updated_at = now
            self.playing = changed["PlaybackStatus"] == "Playing"
            self._on_status(self.playing)
            if self.playing:
                self.poll_position()
        if "Metadata" in changed:
            self._on_metadata(changed["Metadata"])

    def poll_position(self) -> None:
        try:
            self.bus.call(
                SPOTIFY_BUS,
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
            if abs(drift) > 0.08 or not self.playing:
                self.pos_sec = polled
            else:
                self.pos_sec = predicted + drift * 0.28
            self.pos_updated_at = now
        except Exception:
            pass

    def refresh_state(self) -> None:
        try:
            res = self.bus.call_sync(
                SPOTIFY_BUS,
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
            self.playing = False
            self._on_vanished()

    def media_control(self, action: str) -> None:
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
                SPOTIFY_BUS,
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
        if not self.current_track_id or not str(self.current_track_id).startswith("/"):
            return
        pos_s = max(0.0, float(sec))
        pos_us = int(pos_s * 1_000_000)
        try:
            self.bus.call(
                SPOTIFY_BUS,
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
