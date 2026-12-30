from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import hashlib
import hmac
import json
import os
import re
import struct
import time
import urllib.parse
import urllib.request

from .config import APP_SETTINGS, SECRETS_PATH, SPICY_KEY_PATH, log
from .lyrics_models import LyricLine, LyricsResult
from .lyrics_parser import (
    CLEAN_TITLE_RE,
    INST_ONLY_RE,
    SPEED_MODS,
    VARIANT_TAG_RE,
    WORD_TAG_RE,
    _has_cjk_chars,
    _is_interleaved_bilingual_lrc,
    align_lines_to_reference,
    anchor_spans_to_text,
    artist_matches,
    finalize_line_durations,
    lines_text_match,
    parse_lrc,
    parse_ttml_lyrics,
    parse_ttml_time,
    pick_lrclib_match,
    plain_to_lines,
    scale_lines,
    split_bg_vocal,
    text_matches,
    timing_matches_reference,
)

_HEADERS = {"User-Agent": "cava-overlay/2.0"}
_BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_INST_TAG_RE = re.compile(
    r"(?:[\(\[]\s*(?:inst\.?\s+ver\.?|inst\.?|instrumental(?:\s+(?:version|ver\.?|mix|edit))?|karaoke(?:\s+(?:version|ver\.?))?|minus(?:\s+one)?|off\s+vocal)\s*[\)\]]"
    r"|\s[-–—]\s*(?:inst\.?\s+ver\.?|inst\.?|instrumental|karaoke|off\s+vocal)(?:\s+(?:version|ver\.?|mix|edit))?\s*$"
    r"|^\s*(?:instrumental|karaoke|off\s+vocal|inst\.?)\s*$)",
    re.I,
)
_FETCH_POOL = ThreadPoolExecutor(max_workers=10, thread_name_prefix="lyrics")


def is_instrumental_title(title: str) -> bool:
    return bool(_INST_TAG_RE.search(title or ""))

_SP_TOKEN_CACHE: dict[str, object] = {"token": "", "exp": 0.0, "sp_dc": ""}
_SP_TOTP_CACHE: dict[str, object] = {"ver": None, "secret": None, "fetched_at": 0.0}


def _http_get_json(url: str, headers: dict[str, str] | None = None, timeout: float = 4.5):
    req = urllib.request.Request(url, headers=headers or _HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def _get_spicy_api_key() -> str:
    key = os.environ.get("SPICY_LYRICS_API_KEY", "").strip()
    if key:
        return key
    try:
        with open(SPICY_KEY_PATH, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def _extract_spotify_id(track_id: str) -> str:
    raw = str(track_id or "")
    if not raw or "spotify" not in raw.lower():
        return ""
    m = re.search(r"([A-Za-z0-9]{22})$", raw)
    return m.group(1) if m else ""


def _get_spotify_sp_dc() -> str:
    val = os.environ.get("SPOTIFY_SP_DC", "").strip()
    if val:
        return val
    try:
        with open(SECRETS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return str(data.get("sp_dc") or "").strip()
    except OSError:
        pass
    except Exception as exc:
        log.debug("Failed to read secrets.json: %s", exc)
    return ""


def _gen_spotify_totp(secret_bytes: bytes, ts: float) -> str:
    counter = int(ts // 30)
    msg = struct.pack(">Q", counter)
    h = hmac.new(secret_bytes, msg, hashlib.sha1).digest()
    off = h[-1] & 0x0F
    code = (struct.unpack(">I", h[off : off + 4])[0] & 0x7FFFFFFF) % 1000000
    return f"{code:06d}"


def _get_spotify_totp_secret() -> tuple[object, bytes | None]:
    now = time.time()
    cached_secret = _SP_TOTP_CACHE["secret"]
    if cached_secret and (now - float(_SP_TOTP_CACHE["fetched_at"]) < 21600):
        return _SP_TOTP_CACHE["ver"], cached_secret  # type: ignore[return-value]
    try:
        secrets = _http_get_json(
            "https://code.thetadev.de/ThetaDev/spotify-secrets/raw/branch/main/secrets/secretBytes.json",
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=4.5,
        )
        latest = secrets[-1]
        ver = latest["version"]
        raw_bytes = latest["secret"]
        transformed = bytes([b ^ ((i % 33) + 9) for i, b in enumerate(raw_bytes)])
        joined = "".join(str(x) for x in transformed).encode("ascii")
        _SP_TOTP_CACHE.update({"ver": ver, "secret": joined, "fetched_at": now})
        return ver, joined
    except Exception as exc:
        log.debug("Spotify TOTP secret fetch failed: %s", exc)
        return _SP_TOTP_CACHE["ver"], cached_secret  # type: ignore[return-value]


def _get_spotify_access_token() -> str:
    sp_dc = _get_spotify_sp_dc()
    if not sp_dc:
        return ""
    now = time.time()
    if _SP_TOKEN_CACHE["token"] and _SP_TOKEN_CACHE["sp_dc"] == sp_dc and now < float(_SP_TOKEN_CACHE["exp"]) - 60:
        return str(_SP_TOKEN_CACHE["token"])
    try:
        ver, secret = _get_spotify_totp_secret()
        if not ver or not secret:
            return ""
        st = _http_get_json("https://open.spotify.com/api/server-time", headers={"User-Agent": _BROWSER_UA}, timeout=4.5)["serverTime"]
        code_c = _gen_spotify_totp(secret, int(time.time()))
        code_s = _gen_spotify_totp(secret, st)
        url = (
            f"https://open.spotify.com/api/token?reason=init&productType=web-player"
            f"&totp={code_c}&totpServer={code_s}&totpVer={ver}"
        )
        data = _http_get_json(
            url,
            headers={"Cookie": f"sp_dc={sp_dc}", "App-Platform": "WebPlayer", "User-Agent": _BROWSER_UA},
            timeout=4.5,
        )
        tok = str(data.get("accessToken") or "").strip()
        exp_ms = float(data.get("accessTokenExpirationTimestampMs") or 0)
        if tok and not data.get("isAnonymous", False):
            _SP_TOKEN_CACHE.update({
                "token": tok,
                "exp": exp_ms / 1000.0 if exp_ms > 0 else (now + 1800.0),
                "sp_dc": sp_dc,
            })
            return tok
    except Exception as exc:
        log.debug("Spotify token fetch failed: %s", exc)
    return ""


def fetch_spotify_official_lyrics(track_id: str) -> tuple[list[LyricLine] | str, bool] | None:
    sp_id = _extract_spotify_id(track_id)
    if not sp_id:
        return None
    tok = _get_spotify_access_token()
    if not tok:
        return None
    try:
        url = (
            f"https://spclient.wg.spotify.com/color-lyrics/v2/track/{sp_id}"
            "?format=json&vocalRemoval=false&market=from_token"
        )
        payload = _http_get_json(
            url,
            headers={"Authorization": f"Bearer {tok}", "App-Platform": "WebPlayer", "User-Agent": _BROWSER_UA},
            timeout=4.5,
        )
        lyr = payload.get("lyrics") or {}
        sync_type = lyr.get("syncType")
        raw_lines = lyr.get("lines") or []
        if not raw_lines:
            return None
        if sync_type == "LINE_SYNCED":
            lines: list[LyricLine] = []
            for item in raw_lines:
                st = float(item.get("startTimeMs") or 0.0) / 1000.0
                txt = (item.get("words") or "").strip()
                main_txt, bg_txt = split_bg_vocal(txt)
                if INST_ONLY_RE.match(main_txt):
                    main_txt, bg_txt = "", ""
                lines.append(LyricLine(start=st, text=main_txt, bg_text=bg_txt))
            if lines:
                return finalize_line_durations(lines, add_instrumental_breaks=True), True
        elif sync_type == "UNSYNCED":
            plain = "\n".join(
                (item.get("words") or "").strip()
                for item in raw_lines
                if (item.get("words") or "").strip()
            )
            if plain:
                return plain, False
    except Exception as exc:
        log.debug("Spotify official lyrics failed for %s: %s", sp_id, exc)
    return None


def fetch_spicy_lyrics(track_id: str) -> LyricsResult | None:
    sp_id = _extract_spotify_id(track_id)
    api_key = _get_spicy_api_key()
    if not sp_id or not api_key:
        return None
    try:
        url = f"https://api.spicylyrics.org/v1/lyrics/{sp_id}"
        payload = _http_get_json(
            url,
            headers={"Authorization": f"Bearer {api_key}", "User-Agent": "cava-overlay/2.0"},
            timeout=4.5,
        )
        body = payload.get("Body") or payload
        ltype = body.get("Type")
        content = body.get("Content") or []
        lines: list[LyricLine] = []
        is_word = ltype == "Syllable"
        for line in content:
            if line.get("Type") not in ("Line", None):
                continue
            st = float(line.get("StartTime") or 0.0)
            syls = line.get("Syllables") or line.get("Words") or []
            if is_word and syls:
                parts: list[str] = []
                raw_spans: list[tuple[float, float, str]] = []
                for s in syls:
                    wtxt = s.get("Text") or ""
                    if not wtxt:
                        continue
                    wst = float(s.get("StartTime") or st)
                    wend = max(wst + 0.04, float(s.get("EndTime") or (wst + 0.2)))
                    if not s.get("IsPartOfWord", False) and parts:
                        parts.append(" ")
                    parts.append(wtxt)
                    raw_spans.append((wst, wend, wtxt))
                full_txt = "".join(parts).strip()
                main_txt, bg_txt = split_bg_vocal(full_txt)
                if INST_ONLY_RE.match(main_txt):
                    main_txt, bg_txt = "", ""
                words = anchor_spans_to_text(raw_spans, main_txt) if main_txt else []
                lines.append(LyricLine(start=st, text=main_txt, words=words, bg_text=bg_txt))
            else:
                txt = (line.get("Text") or "").strip()
                main_txt, bg_txt = split_bg_vocal(txt)
                if INST_ONLY_RE.match(main_txt):
                    main_txt, bg_txt = "", ""
                lines.append(LyricLine(start=st, text=main_txt, bg_text=bg_txt))
        if lines:
            return LyricsResult(
                lines=finalize_line_durations(lines, add_instrumental_breaks=True),
                is_synced=(ltype != "Static"),
                is_word_synced=is_word and any(ln.has_real_words for ln in lines),
                source="spicy-word" if is_word else "spicy-line",
            )
    except Exception as exc:
        log.debug("Spicy lyrics failed for %s: %s", sp_id, exc)
    return None


def fetch_betterlyrics(artist: str, title: str, album: str, duration_s: float) -> LyricsResult | None:
    if not artist or not title:
        return None
    clean_title = CLEAN_TITLE_RE.sub("", title).strip() or title
    attempts = [
        (title, album or "", int(duration_s or 0)),
        (clean_title, "", 0),
    ]
    line_fb: LyricsResult | None = None
    for q_title, q_album, q_dur in attempts:
        try:
            url = (
                "https://api.betterlyrics.org/getLyrics"
                f"?s={urllib.parse.quote(q_title)}"
                f"&a={urllib.parse.quote(artist)}"
                f"&al={urllib.parse.quote(q_album)}"
                f"&d={q_dur}"
            )
            data = _http_get_json(url, timeout=4.5)
            if isinstance(data, dict) and data.get("ttml"):
                lines, is_word = parse_ttml_lyrics(data["ttml"], duration_s=duration_s)
                if lines:
                    res = LyricsResult(
                        lines=lines,
                        is_synced=True,
                        is_word_synced=is_word,
                        source="betterlyrics-word" if is_word else "betterlyrics-line",
                    )
                    if is_word:
                        return res
                    if line_fb is None:
                        line_fb = res
        except Exception as exc:
            log.debug("BetterLyrics failed for %s - %s: %s", artist, q_title, exc)
    return line_fb


def _meta_title_matches(req_title: str, got_title: str) -> bool:
    if not req_title or not got_title:
        return True
    req_clean = re.sub(r"\s+-\s+.*$", "", CLEAN_TITLE_RE.sub("", req_title)).strip().lower()
    got_clean = re.sub(r"\s+-\s+.*$", "", CLEAN_TITLE_RE.sub("", got_title)).strip().lower()
    req_tokens = re.findall(r"[^\W_]+", req_clean)
    got_tokens = re.findall(r"[^\W_]+", got_clean)
    if not req_tokens or not got_tokens:
        return True
    if req_tokens == got_tokens:
        return True
    req_set, got_set = set(req_tokens), set(got_tokens)
    if len(req_set) <= 3 and req_set != got_set:
        return False
    if len(got_set - req_set) >= 2 or len(req_set - got_set) >= 2:
        return False
    return True


def fetch_lyricsplus(artist: str, title: str, album: str, duration_s: float) -> LyricsResult | None:
    clean_title = CLEAN_TITLE_RE.sub("", title).strip() or title
    data = None
    attempts = [
        (title, album or ""),
        (clean_title, album or "") if clean_title != title else None,
        (clean_title, "") if album else None,
    ]
    for item in attempts:
        if item is None:
            continue
        q_title, q_album = item
        try:
            url = (
                "https://lyricsplus.binimum.org/v2/lyrics/get"
                f"?title={urllib.parse.quote(q_title)}"
                f"&artist={urllib.parse.quote(artist)}"
                f"&album={urllib.parse.quote(q_album)}"
                f"&duration={int(duration_s or 0)}"
            )
            cand = _http_get_json(url, timeout=4.0)
            if cand and cand.get("lyrics"):
                data = cand
                break
        except Exception as exc:
            log.debug("LyricsPlus failed for %s - %s: %s", artist, q_title, exc)
    if not data:
        return None

    meta = data.get("metadata") or {}
    meta_artist = (meta.get("artist") or "").strip().lower()
    req_artist = (artist or "").strip().lower()
    if req_artist and meta_artist:
        a_req = re.sub(r"[\W_]+", "", req_artist)
        a_got = re.sub(r"[\W_]+", "", meta_artist)
        if a_req and a_got and (a_req not in a_got and a_got not in a_req):
            return None

    meta_title = meta.get("title") or ""
    if meta_title and not _meta_title_matches(title, meta_title):
        log.debug("LyricsPlus title mismatch: req=%r got=%r", title, meta_title)
        return None
    req_variants = {v.lower() for v in VARIANT_TAG_RE.findall(title)}
    got_variants = {v.lower() for v in VARIANT_TAG_RE.findall(meta_title)}
    if got_variants - req_variants:
        return None

    meta_dur = meta.get("duration")
    total_dur_raw = meta.get("totalDuration")
    if not meta_dur and total_dur_raw:
        meta_dur = parse_ttml_time(str(total_dur_raw))
    is_vocal_end_only = False
    if not meta_dur:
        sparts = meta.get("songParts") or []
        if sparts and isinstance(sparts[-1], dict):
            pdur = float(sparts[-1].get("time") or 0) + float(sparts[-1].get("duration") or 0)
            if pdur > 1000:
                meta_dur = pdur / 1000.0
                is_vocal_end_only = True
    if duration_s and meta_dur:
        dur_f = float(duration_s)
        md_f = float(meta_dur)
        if is_vocal_end_only:
            if md_f > dur_f + 12 or md_f < dur_f * 0.45:
                return None
        elif abs(md_f - dur_f) > 12:
            return None

    ltype = data.get("type")
    if ltype not in ("Word", "Line"):
        return None

    is_word = ltype == "Word"
    parsed: list[LyricLine] = []
    for item in data.get("lyrics") or []:
        st = float(item.get("time") or 0) / 1000.0
        dur = float(item.get("duration") or 0) / 1000.0
        syls = item.get("syllabus") or []
        raw_spans: list[tuple[float, float, str]] = []
        if is_word and syls:
            for s in syls:
                wtxt = s.get("text") or ""
                if not wtxt:
                    continue
                wt = float(s.get("time") or 0) / 1000.0
                wd = max(40.0, float(s.get("duration") or 0)) / 1000.0
                raw_spans.append((wt, wt + wd, wtxt))
            full_txt = (item.get("text") or "".join(w[2] for w in raw_spans)).strip()
        else:
            full_txt = (item.get("text") or "").strip()

        main_txt, bg_txt = split_bg_vocal(full_txt)
        if INST_ONLY_RE.match(main_txt):
            main_txt, bg_txt = "", ""

        main_raw = raw_spans
        bg_raw: list[tuple[float, float, str]] = []
        if raw_spans and bg_txt and main_txt:
            trimmed: list[tuple[float, float, str]] = []
            acc_len = 0
            target_len = len(main_txt)
            for wt, wend, wtxt in raw_spans:
                if acc_len < target_len:
                    trimmed.append((wt, wend, wtxt))
                    acc_len += len(wtxt)
                else:
                    bg_raw.append((wt, wend, wtxt))
            main_raw = trimmed
            if main_raw:
                dur = max(0.3, main_raw[-1][1] - st)

        if len(main_raw) >= 2 and (main_raw[1][0] - main_raw[0][0]) > 3.5 and (main_raw[0][1] - main_raw[0][0]) > 3.5:
            lead_dur = min(0.85, max(0.35, len(main_raw[0][2].strip()) * 0.18 + 0.25))
            new_w0_start = max(main_raw[0][0], main_raw[1][0] - lead_dur)
            main_raw[0] = (new_w0_start, min(main_raw[0][1], main_raw[1][0]), main_raw[0][2])
            st = new_w0_start
            dur = max(0.3, main_raw[-1][1] - st)

        words = anchor_spans_to_text(main_raw, main_txt) if (is_word and main_raw and main_txt) else []
        bg_words = anchor_spans_to_text(bg_raw, bg_txt) if (is_word and bg_raw and bg_txt) else []
        end_t = (st + dur) if dur > 0 else None
        parsed.append(LyricLine(start=st, end=end_t, text=main_txt, words=words, bg_text=bg_txt, bg_words=bg_words))

    if not parsed:
        return None
    lines = finalize_line_durations(parsed, add_instrumental_breaks=True)
    if got_variants == set() and (req_variants & SPEED_MODS) and duration_s and meta_dur and float(meta_dur) > 10:
        t_scale = float(duration_s) / float(meta_dur)
        if 0.65 <= t_scale <= 1.45:
            lines = scale_lines(lines, t_scale)
    return LyricsResult(
        lines=lines,
        is_synced=True,
        is_word_synced=is_word and any(ln.has_real_words for ln in lines),
        source="lyricsplus-word" if is_word else "lyricsplus-line",
    )


def _cjk_lrc_matches_plain(syn_lrc: str, ref_plain: str) -> bool:
    syn_txt = re.sub(r"[\s\W_]+", "", re.sub(r"\[\d+:\d+(?:\.\d+)?\]|<\d+:\d+(?:\.\d+)?>", "", syn_lrc))
    ref_txt = re.sub(r"[\s\W_]+", "", ref_plain)
    if len(syn_txt) < 12 or len(ref_txt) < 12:
        return False
    grams = {ref_txt[i : i + 4] for i in range(0, min(len(ref_txt), 240) - 3)}
    if not grams:
        return False
    hits = sum(1 for g in grams if g in syn_txt)
    return (hits / len(grams)) >= 0.35


def _find_lrclib_cjk_by_plain(artist: str, duration_s: float, ref_plain: str) -> LyricsResult | None:
    if not artist or not ref_plain or not _has_cjk_chars(ref_plain):
        return None
    try:
        url = f"https://lrclib.net/api/search?q={urllib.parse.quote(artist)}"
        results = _http_get_json(url, timeout=4.0)
    except Exception as exc:
        log.debug("LRCLIB artist CJK fallback failed for %s: %s", artist, exc)
        return None
    if not isinstance(results, list):
        return None
    best: tuple[float, str] | None = None
    for item in results:
        syn = item.get("syncedLyrics") or ""
        if not syn or not _has_cjk_chars(syn):
            continue
        if not artist_matches(artist, item.get("artistName") or ""):
            continue
        item_dur = float(item.get("duration") or 0)
        if duration_s > 0 and item_dur > 0 and abs(item_dur - duration_s) > 4.5:
            continue
        if not _cjk_lrc_matches_plain(syn, ref_plain):
            continue
        sc = -abs(item_dur - duration_s) if (duration_s > 0 and item_dur > 0) else 0.0
        if WORD_TAG_RE.search(syn):
            sc += 50.0
        if _is_interleaved_bilingual_lrc(syn):
            sc -= 20.0
        if best is None or sc > best[0]:
            best = (sc, syn)
    if not best:
        return None
    lines, is_word = parse_lrc(best[1])
    if not lines:
        return None
    return LyricsResult(
        lines=lines,
        is_synced=True,
        is_word_synced=is_word,
        source="lrclib-word" if is_word else "lrclib-line",
    )


def fetch_lrclib(artist: str, title: str, album: str, duration_s: float) -> tuple[LyricsResult | None, str | None]:
    clean_title = CLEAN_TITLE_RE.sub("", title).strip() or title
    req_speed_mods = {v.lower() for v in VARIANT_TAG_RE.findall(title)} & SPEED_MODS
    want_cjk = _has_cjk_chars(artist) or _has_cjk_chars(title)
    plain_fb: str | None = None
    line_fb: LyricsResult | None = None

    try:
        url = (
            "https://lrclib.net/api/get"
            f"?artist_name={urllib.parse.quote(artist)}"
            f"&track_name={urllib.parse.quote(title)}"
            f"&album_name={urllib.parse.quote(album)}"
            f"&duration={int(duration_s or 0)}"
        )
        data = _http_get_json(url, timeout=4.5)
        if isinstance(data, dict):
            if data.get("instrumental") is True and not data.get("syncedLyrics"):
                return LyricsResult(lines=[], is_synced=True, is_word_synced=False, source="instrumental"), None
            if data.get("syncedLyrics"):
                lines, is_word = parse_lrc(data["syncedLyrics"])
                mdur = float(data.get("duration") or 0)
                if req_speed_mods and duration_s and mdur > 10:
                    sc = float(duration_s) / mdur
                    if 0.65 <= sc <= 1.45:
                        lines = scale_lines(lines, sc)
                res = LyricsResult(
                    lines=lines,
                    is_synced=True,
                    is_word_synced=is_word,
                    source="lrclib-word" if is_word else "lrclib-line",
                )
                if is_word:
                    return res, plain_fb
                line_fb = res
            if data.get("plainLyrics"):
                plain_fb = data["plainLyrics"]
    except Exception as exc:
        log.debug("LRCLIB exact get failed for %s - %s: %s", artist, title, exc)

    fb_has_cjk = bool(line_fb and any(_has_cjk_chars(ln.text) for ln in line_fb.lines))
    if line_fb is None or (want_cjk and not fb_has_cjk):
        try:
            url = f"https://lrclib.net/api/search?q={urllib.parse.quote(f'{artist} {clean_title}')}"
            results = _http_get_json(url, timeout=4.5)
            if isinstance(results, list):
                synced, plain = pick_lrclib_match(
                    results, artist, clean_title, album, duration_s, max_dur_diff=8, prefer_cjk=want_cjk
                )
                if synced:
                    lines, is_word = parse_lrc(synced)
                    res = LyricsResult(
                        lines=lines,
                        is_synced=True,
                        is_word_synced=is_word,
                        source="lrclib-word" if is_word else "lrclib-line",
                    )
                    if is_word:
                        return res, plain_fb
                    if line_fb is None or (want_cjk and _has_cjk_chars(synced) and not fb_has_cjk):
                        line_fb = res
                elif req_speed_mods and duration_s:
                    for item in results:
                        if item.get("syncedLyrics") and float(item.get("duration") or 0) > 10:
                            it_vars = {v.lower() for v in VARIANT_TAG_RE.findall(item.get("trackName") or "")}
                            if not (it_vars & SPEED_MODS):
                                sc = float(duration_s) / float(item["duration"])
                                if 0.65 <= sc <= 1.45:
                                    lines, is_word = parse_lrc(item["syncedLyrics"])
                                    line_fb = LyricsResult(
                                        lines=scale_lines(lines, sc),
                                        is_synced=True,
                                        is_word_synced=is_word,
                                        source="lrclib-scaled",
                                    )
                                    break
                if plain and not plain_fb:
                    plain_fb = plain
                if line_fb is None and plain_fb and any(
                    item.get("instrumental") is True
                    and not item.get("syncedLyrics")
                    and artist_matches(artist, item.get("artistName") or "")
                    and text_matches(clean_title, CLEAN_TITLE_RE.sub("", item.get("trackName") or "").strip(), min_sub=4)
                    and (not duration_s or abs(float(item.get("duration") or 0) - duration_s) <= 8)
                    for item in results
                ):
                    log.info("Rejected unsynced LRCLIB lyrics for %s — %s: matching instrumental entry exists", artist, title)
                    return LyricsResult(lines=[], is_synced=True, is_word_synced=False, source="instrumental"), None
        except Exception as exc:
            log.debug("LRCLIB search failed for %s - %s: %s", artist, clean_title, exc)

    return line_fb, plain_fb


def fetch_synced_lyrics(
    artist: str,
    title: str,
    album: str,
    duration_s: float,
    track_id: str = "",
) -> LyricsResult:
    t0 = time.monotonic()
    if is_instrumental_title(title):
        return LyricsResult(lines=[], is_synced=True, is_word_synced=False, source="instrumental")

    use_word_sources = bool(APP_SETTINGS.get("use_lyricsplus", True))
    use_lrclib = bool(APP_SETTINGS.get("use_lrclib", True))

    sp_official = None
    spicy_res = None
    bl_res = None
    lp_res = None
    lrc_res = None
    lrc_plain = None

    has_sp_id = bool(_extract_spotify_id(track_id))
    has_sp_dc = bool(_get_spotify_sp_dc()) and has_sp_id
    futs = {
        name: fut
        for name, fut in (
            ("spotify", _FETCH_POOL.submit(fetch_spotify_official_lyrics, track_id) if has_sp_dc else None),
            ("spicy", _FETCH_POOL.submit(fetch_spicy_lyrics, track_id) if (use_word_sources and has_sp_id and _get_spicy_api_key()) else None),
            ("betterlyrics", _FETCH_POOL.submit(fetch_betterlyrics, artist, title, album, duration_s) if use_word_sources else None),
            ("lyricsplus", _FETCH_POOL.submit(fetch_lyricsplus, artist, title, album, duration_s) if use_word_sources else None),
            ("lrclib", _FETCH_POOL.submit(fetch_lrclib, artist, title, album, duration_s) if use_lrclib else None),
        )
        if fut is not None
    }
    fut_to_name = {fut: name for name, fut in futs.items()}
    pending = set(futs.values())
    deadline = t0 + 6.0
    word_ready_at: float | None = None
    line_ready_at: float | None = None

    while pending:
        now = time.monotonic()
        rem = deadline - now
        if rem <= 0.0:
            break
        sp_fut = futs.get("spotify")
        if word_ready_at is not None and sp_fut in pending:
            sp_rem = (word_ready_at + 1.5) - now
            if sp_rem <= 0.0:
                break
            rem = min(rem, sp_rem)
        elif line_ready_at is not None:
            word_pending = any(
                f in pending
                for f in (futs.get("betterlyrics"), futs.get("lyricsplus"), futs.get("spicy"))
                if f is not None
            )
            sp_pending = sp_fut is not None and sp_fut in pending
            if not word_pending and not sp_pending:
                break
            wait_cap = 3.2 if (word_pending and bl_res is None and lp_res is None) else 1.5
            ln_rem = (line_ready_at + wait_cap) - now
            if ln_rem <= 0.0:
                break
            rem = min(rem, ln_rem)
        done, pending = wait(pending, timeout=rem, return_when=FIRST_COMPLETED)
        if not done:
            break
        for fut in done:
            name = fut_to_name[fut]
            try:
                val = fut.result()
            except Exception as exc:
                log.debug("Lyrics source %s error: %s", name, exc)
                continue
            if name == "spotify":
                sp_official = val
            elif name == "spicy":
                spicy_res = val
            elif name == "betterlyrics":
                bl_res = val
            elif name == "lyricsplus":
                lp_res = val
            elif name == "lrclib" and val is not None:
                lrc_res, lrc_plain = val

        if spicy_res and spicy_res.lines and spicy_res.is_word_synced:
            break
        has_full_word = any(
            res and res.is_word_synced and sum(1 for ln in res.lines if ln.text.strip()) >= 7
            for res in (bl_res, lp_res)
        )
        if has_full_word:
            if sp_fut not in pending:
                break
            if word_ready_at is None:
                word_ready_at = time.monotonic()
        elif line_ready_at is None and any(
            res and res.is_synced and sum(1 for ln in res.lines if ln.text.strip()) >= 5
            for res in (bl_res, lp_res, lrc_res)
        ):
            line_ready_at = time.monotonic()

    for fut in pending:
        fut.cancel()
        log.info("Lyrics source %s skipped/timed out for %s — %s", fut_to_name[fut], artist, title)

    if not use_word_sources and lrc_res and lrc_res.is_word_synced:
        lrc_res = LyricsResult(
            lines=lrc_res.lines,
            is_synced=lrc_res.is_synced,
            is_word_synced=False,
            source="lrclib-line",
        )

    sp_lines: list[LyricLine] | None = None
    sp_plain: str | None = None
    if sp_official is not None:
        if sp_official[1]:
            sp_lines = sp_official[0]  # type: ignore[assignment]
        else:
            sp_plain = sp_official[0]  # type: ignore[assignment]

    def _matches_spotify(res: LyricsResult | None) -> bool:
        if not res or not res.lines:
            return False
        if not sp_lines:
            return True
        if not lines_text_match(res.lines, sp_lines):
            return False
        ok = timing_matches_reference(res.lines, sp_lines)
        if not ok:
            log.info("Rejected %s: timestamps diverge from Spotify", res.source)
        return ok

    def _looks_sparse_vs(cand: LyricsResult | None, ref: LyricsResult | None) -> bool:
        if not cand or not cand.lines or not ref or not ref.lines:
            return False
        n_c = sum(1 for ln in cand.lines if ln.text.strip())
        n_r = sum(1 for ln in ref.lines if ln.text.strip())
        return n_c <= 6 and n_r >= max(n_c * 2, 10)

    chosen: LyricsResult | None = None
    if spicy_res and spicy_res.lines and spicy_res.is_word_synced:
        chosen = spicy_res
    elif bl_res and bl_res.is_word_synced and _matches_spotify(bl_res) and not _looks_sparse_vs(bl_res, lrc_res):
        chosen = bl_res
    elif lp_res and lp_res.is_word_synced and _matches_spotify(lp_res) and not _looks_sparse_vs(lp_res, lrc_res):
        chosen = lp_res
    elif lrc_res and lrc_res.is_word_synced and _matches_spotify(lrc_res):
        chosen = lrc_res
    elif sp_lines:
        chosen = LyricsResult(lines=sp_lines, is_synced=True, is_word_synced=False, source="spotify-line")
    elif spicy_res and spicy_res.lines:
        chosen = spicy_res
    elif bl_res and bl_res.lines and not _looks_sparse_vs(bl_res, lrc_res):
        chosen = bl_res
    elif lp_res and lp_res.lines and not _looks_sparse_vs(lp_res, lrc_res):
        chosen = lp_res
    elif lrc_res and lrc_res.lines:
        chosen = lrc_res
        if not any(_has_cjk_chars(ln.text) for ln in lrc_res.lines):
            ref_cjk = sp_plain if (sp_plain and _has_cjk_chars(sp_plain)) else (
                lrc_plain if (lrc_plain and _has_cjk_chars(lrc_plain)) else None
            )
            if ref_cjk:
                cjk_res = _find_lrclib_cjk_by_plain(artist, duration_s, ref_cjk)
                if cjk_res and cjk_res.lines:
                    chosen = cjk_res
    elif lrc_plain:
        chosen = LyricsResult(lines=plain_to_lines(lrc_plain, duration_s), is_synced=False, source="lrclib-plain")
    elif sp_plain:
        chosen = LyricsResult(lines=plain_to_lines(sp_plain, duration_s), is_synced=False, source="spotify-plain")
    else:
        chosen = LyricsResult(lines=[], is_synced=True, source="none")

    if sp_lines and chosen.lines and chosen.is_synced and not chosen.source.startswith(("spotify", "spicy")):
        aligned, med_dt, n_match = align_lines_to_reference(
            chosen.lines,
            sp_lines,
            preserve_word_timing=chosen.is_word_synced,
        )
        if aligned is not chosen.lines:
            chosen = LyricsResult(
                lines=aligned,
                is_synced=chosen.is_synced,
                is_word_synced=chosen.is_word_synced,
                source=chosen.source,
            )
            log.info(
                "Aligned %s to Spotify master: offset=%+dms (matched=%d)",
                chosen.source,
                int(round(med_dt * 1000.0)),
                n_match,
            )

    log.info(
        "Lyrics for %s — %s: source=%s lines=%d word=%s (%.2fs)",
        artist,
        title,
        chosen.source,
        len(chosen.lines),
        chosen.is_word_synced,
        time.monotonic() - t0,
    )
    return chosen
