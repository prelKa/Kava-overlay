from __future__ import annotations

import re
import urllib.request

from .config import log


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
