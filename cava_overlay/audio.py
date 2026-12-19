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
        self._tap_lock = threading.Lock()
        self._tap_running = False
        self._last_tap_check = 0.0

    def ensure_tap_async(self, now: float, min_interval: float = 8.0) -> None:
        if (now - self._last_tap_check) < min_interval:
            return
        with self._tap_lock:
            if self._tap_running:
                return
            self._tap_running = True
            self._last_tap_check = now

        def worker() -> None:
            try:
                self.ensure_spotify_audio_tap()
            finally:
                with self._tap_lock:
                    self._tap_running = False

        threading.Thread(target=worker, daemon=True, name="pw-tap").start()

    def ensure_spotify_audio_tap(self) -> None:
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
            if "cava_spotify_tap:playback_FL" in existing_links and "cava_spotify_tap:playback_FR" in existing_links:
                return
            ports_out = subprocess.run(
                ["pw-link", "-o"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            ).stdout.splitlines()
            for ch in ("FL", "FR"):
                matched = [
                    p.strip()
                    for p in ports_out
                    if "spotify" in p.lower()
                    and "cava_spotify_tap" not in p.lower()
                    and ":output_" in p
                    and p.strip().endswith(f"_{ch}")
                ]
                if not matched:
                    matched = [f"spotify:output_{ch}"]
                for src_port in matched:
                    subprocess.run(
                        ["pw-link", src_port, f"cava_spotify_tap:playback_{ch}"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=2,
                        check=False,
                    )
        except Exception as exc:
            log.debug("Audio tap check failed: %s", exc)

    def start(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            return
        threading.Thread(target=self.ensure_spotify_audio_tap, daemon=True, name="pw-tap-init").start()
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
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except OSError:
                pass
        self.proc = None

    def read_latest(self) -> bool:
        if self.proc is None or self.proc.stdout is None:
            return False
        try:
            fd = self.proc.stdout.fileno()
        except ValueError:
            return False
        latest: bytes | None = None
        bars = self.bars
        while True:
            r, _, _ = select.select([fd], [], [], 0)
            if not r:
                break
            try:
                chunk = os.read(fd, bars * 8)
            except BlockingIOError:
                break
            except OSError:
                return False
            if not chunk:
                break
            if len(chunk) >= bars:
                offset = len(chunk) - (len(chunk) % bars) - bars
                if offset >= 0:
                    latest = chunk[offset : offset + bars]
        if latest is None:
            return False
        inv = 1.0 / 255.0
        for i in range(bars):
            self.values[i] = latest[i] * inv
        return True
