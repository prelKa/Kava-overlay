from __future__ import annotations

import os
import select
import subprocess
import threading

from .config import BARS, CAVA_CONF, log


class AudioCapture:

    def __init__(self, bars: int = BARS) -> None:
        self.bars = bars
        self.values: list[float] = [0.0] * bars
        self.proc: subprocess.Popen[bytes] | None = None
        self._buf = bytearray()
        self._tap_lock = threading.Lock()
        self._tap_running = False
        self._last_tap_check = 0.0
        self._linked_hint: str | None = None

    def ensure_tap_async(self, now: float, min_interval: float = 8.0, player_hint: str = "spotify") -> None:
        hint = (player_hint or "spotify").lower().strip()
        hint_changed = self._linked_hint is not None and hint != self._linked_hint
        if not hint_changed and (now - self._last_tap_check) < min_interval:
            return
        with self._tap_lock:
            if self._tap_running:
                return
            self._tap_running = True
            self._last_tap_check = now

        def worker() -> None:
            try:
                self.ensure_spotify_audio_tap(player_hint=hint)
            finally:
                with self._tap_lock:
                    self._tap_running = False

        threading.Thread(target=worker, daemon=True, name="pw-tap").start()

    def _clear_tap_links(self, existing_links: str) -> None:
        src = None
        for raw in existing_links.splitlines():
            line = raw.strip()
            if not raw.startswith((" ", "\t")):
                src = line
                continue
            if "|<-" in line and src in ("cava_spotify_tap:playback_FL", "cava_spotify_tap:playback_FR"):
                upstream = line.split("|<-", 1)[1].strip()
                if upstream:
                    subprocess.run(
                        ["pw-link", "-d", upstream, src],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=2,
                        check=False,
                    )

    def _tap_has_monitor_link(self, existing_links: str) -> bool:
        src = None
        for raw in existing_links.splitlines():
            line = raw.strip()
            if not raw.startswith((" ", "\t")):
                src = line
                continue
            if "|<-" in line and src in ("cava_spotify_tap:playback_FL", "cava_spotify_tap:playback_FR"):
                if ":monitor_" in line:
                    return True
        return False

    def _tap_has_foreign_link(self, existing_links: str, keywords: list[str]) -> bool:
        src = None
        for raw in existing_links.splitlines():
            line = raw.strip()
            if not raw.startswith((" ", "\t")):
                src = line
                continue
            if "|<-" in line and src in ("cava_spotify_tap:playback_FL", "cava_spotify_tap:playback_FR"):
                upstream = line.split("|<-", 1)[1].strip().lower()
                if not any(kw in upstream for kw in keywords):
                    return True
        return False

    def _player_keywords(self, hint: str) -> list[str]:
        keywords = [hint]
        if any(k in hint for k in ("chromium", "chrome", "brave", "vivaldi", "edge")):
            keywords.extend(["chromium", "chrome", "brave"])
        elif "firefox" in hint or "zen" in hint or "librewolf" in hint:
            keywords.extend(["firefox", "zen", "librewolf"])
        return keywords

    def ensure_spotify_audio_tap(self, player_hint: str = "spotify") -> None:
        hint = (player_hint or "spotify").lower().strip()
        keywords = self._player_keywords(hint)
        try:
            sinks = subprocess.run(
                ["pactl", "list", "short", "sinks"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            ).stdout
            if "cava_spotify_tap" not in sinks:
                subprocess.run(
                    [
                        "pactl",
                        "load-module",
                        "module-null-sink",
                        "sink_name=cava_spotify_tap",
                        "sink_properties=device.description=CavaSpotifyTap",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=2,
                    check=False,
                )
            existing_links = subprocess.run(
                ["pw-link", "-l"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            ).stdout
            hint_changed = self._linked_hint is not None and hint != self._linked_hint
            if hint_changed or self._tap_has_monitor_link(existing_links) or self._tap_has_foreign_link(existing_links, keywords):
                self._clear_tap_links(existing_links)
            elif "cava_spotify_tap:playback_FL" in existing_links and "cava_spotify_tap:playback_FR" in existing_links:
                self._linked_hint = hint
                return

            ports_out = subprocess.run(
                ["pw-link", "-o"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            ).stdout.splitlines()

            linked_any = False
            for ch in ("FL", "FR"):
                matched = [
                    p.strip()
                    for p in ports_out
                    if any(kw in p.lower() for kw in keywords)
                    and "cava_spotify_tap" not in p.lower()
                    and "discord" not in p.lower()
                    and "webrtc" not in p.lower()
                    and ":output_" in p
                    and p.strip().endswith(f"_{ch}")
                ]
                if not matched and hint == "spotify":
                    matched = [f"spotify:output_{ch}"]
                for src_port in matched:
                    res = subprocess.run(
                        ["pw-link", src_port, f"cava_spotify_tap:playback_{ch}"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=2,
                        check=False,
                    )
                    if res.returncode == 0:
                        linked_any = True
            if linked_any:
                self._linked_hint = hint
            else:
                self._linked_hint = None
        except Exception as exc:
            log.debug("Audio tap check failed: %s", exc)

    def start(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            return
        self._buf.clear()
        try:
            self.proc = subprocess.Popen(
                ["cava", "-p", CAVA_CONF],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                bufsize=0,
            )
            if self.proc.stdout is not None:
                os.set_blocking(self.proc.stdout.fileno(), False)
        except Exception as exc:
            log.warning("Failed to start cava: %s", exc)
            self.proc = None

    def stop(self) -> None:
        self.values = [0.0] * self.bars
        self._buf.clear()
        proc = self.proc
        self.proc = None
        if proc is not None:
            if proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=0.4)
                except subprocess.TimeoutExpired:
                    try:
                        proc.kill()
                        proc.wait(timeout=0.4)
                    except Exception:
                        pass
                except OSError:
                    pass
            if proc.stdout is not None:
                try:
                    proc.stdout.close()
                except OSError:
                    pass

    def read_latest(self) -> bool:
        if self.proc is None or self.proc.stdout is None:
            return False
        try:
            fd = self.proc.stdout.fileno()
        except ValueError:
            return False
        bars = self.bars
        eof = False
        while True:
            r, _, _ = select.select([fd], [], [], 0)
            if not r:
                break
            try:
                chunk = os.read(fd, bars * 16)
            except BlockingIOError:
                break
            except OSError:
                eof = True
                break
            if not chunk:
                eof = True
                break
            self._buf.extend(chunk)
        if eof and self.proc.poll() is not None:
            self.stop()
        n_frames = len(self._buf) // bars
        if n_frames <= 0:
            return False
        start = (n_frames - 1) * bars
        latest = bytes(self._buf[start : start + bars])
        del self._buf[: n_frames * bars]
        inv = 1.0 / 255.0
        for i in range(bars):
            self.values[i] = latest[i] * inv
        return True
