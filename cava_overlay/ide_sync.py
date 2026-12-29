from __future__ import annotations

import base64
from collections import deque
import colorsys
import glob
import hashlib
import json
import os
import random
import re
import socket
import threading
import urllib.request

from .config import APP_SETTINGS, CACHE_DIR, hex_to_rgb, log

_DOKI_THEMES_CACHE: list[dict] | None = None
_DOKI_LAST_ID: str | None = None
_DOKI_RECENT_IDS: deque[str] = deque(maxlen=8)
_DOKI_BASE_CSS_CACHE: str | None = None
_DOKI_LIVE_CSS = ""
_IDE_ENV_CACHE: dict | None = None

_WS_CLIENTS: list[socket.socket] = []
_WS_LOCK = threading.Lock()
_WS_STARTED = False
_WS_EVENT = threading.Event()
_WS_CTRL_QUEUE: deque[str] = deque(maxlen=16)
_WS_EQ_LATEST: str | None = None


def _ws_encode_text(msg: str) -> bytes:
    data = msg.encode("utf-8")
    n = len(data)
    if n < 126:
        hdr = bytes([0x81, n])
    elif n < 65536:
        hdr = bytes([0x81, 126]) + n.to_bytes(2, "big")
    else:
        hdr = bytes([0x81, 127]) + n.to_bytes(8, "big")
    return hdr + data


def has_ws_clients() -> bool:
    return bool(_WS_CLIENTS)


def _enqueue_ws(msg: str, is_eq: bool = False) -> None:
    global _WS_EQ_LATEST
    if not msg:
        return
    with _WS_LOCK:
        if not _WS_CLIENTS:
            return
        if is_eq:
            _WS_EQ_LATEST = msg
        else:
            _WS_CTRL_QUEUE.append(msg)
    _WS_EVENT.set()


def _ws_sender_loop() -> None:
    global _WS_EQ_LATEST
    while True:
        _WS_EVENT.wait()
        _WS_EVENT.clear()
        batch: list[str] = []
        with _WS_LOCK:
            while _WS_CTRL_QUEUE:
                batch.append(_WS_CTRL_QUEUE.popleft())
            if _WS_EQ_LATEST is not None:
                batch.append(_WS_EQ_LATEST)
                _WS_EQ_LATEST = None
            clients = list(_WS_CLIENTS)
        if not batch or not clients:
            continue
        for msg in batch:
            frame = _ws_encode_text(msg)
            dead: list[socket.socket] = []
            for s in clients:
                try:
                    s.sendall(frame)
                except OSError:
                    dead.append(s)
            if dead:
                with _WS_LOCK:
                    for s in dead:
                        if s in _WS_CLIENTS:
                            _WS_CLIENTS.remove(s)
                        if s in clients:
                            clients.remove(s)
                        try:
                            s.close()
                        except OSError:
                            pass


def _ide_prefs_payload() -> str:
    return json.dumps({
        "type": "ide_prefs",
        "sticker_enabled": bool(APP_SETTINGS.get("ide_sticker_enabled", True)),
        "sticker_size": int(APP_SETTINGS.get("ide_sticker_size", 220)),
        "wp_enabled": bool(APP_SETTINGS.get("ide_wp_enabled", True)),
    })


def broadcast_ide_prefs() -> None:
    _enqueue_ws(_ide_prefs_payload(), is_eq=False)


def broadcast_eq(payload: dict) -> None:
    if not _WS_CLIENTS:
        return
    _enqueue_ws(json.dumps(payload), is_eq=True)


def ensure_ws_server() -> None:
    _start_ws_server()


def _start_ws_server() -> None:
    global _WS_STARTED
    if _WS_STARTED:
        return

    try:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 47891))
        srv.listen(8)
    except OSError as exc:
        log.debug("Doki WS server bind failed: %s", exc)
        return
    _WS_STARTED = True

    def serve() -> None:
        while True:
            conn = None
            try:
                conn, _ = srv.accept()
                conn.settimeout(2.0)
                req = conn.recv(4096).decode("utf-8", "ignore")
                m = re.search(r"Sec-WebSocket-Key:\s*(\S+)", req, re.I)
                if not m:
                    conn.close()
                    continue
                acc = base64.b64encode(
                    hashlib.sha1((m.group(1) + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()
                ).decode("ascii")
                resp = (
                    "HTTP/1.1 101 Switching Protocols\r\n"
                    "Upgrade: websocket\r\n"
                    "Connection: Upgrade\r\n"
                    f"Sec-WebSocket-Accept: {acc}\r\n\r\n"
                )
                conn.sendall(resp.encode("ascii"))
                conn.settimeout(0.5)
                if _DOKI_LIVE_CSS:
                    conn.sendall(_ws_encode_text(_DOKI_LIVE_CSS))
                conn.sendall(_ws_encode_text(_ide_prefs_payload()))
                with _WS_LOCK:
                    _WS_CLIENTS.append(conn)
                conn = None
            except Exception:
                if conn is not None:
                    try:
                        conn.close()
                    except OSError:
                        pass

    threading.Thread(target=serve, daemon=True, name="doki-ws-srv").start()
    threading.Thread(target=_ws_sender_loop, daemon=True, name="doki-ws-tx").start()


def detect_ide_env() -> dict:
    global _IDE_ENV_CACHE
    if _IDE_ENV_CACHE is not None:
        return _IDE_ENV_CACHE
    candidates = [
        {
            "kind": "codium",
            "label": "VSCodium",
            "procs": ("codium", "vscodium"),
            "settings": os.path.expanduser("~/.config/VSCodium/User/settings.json"),
            "ext_globs": [
                os.path.expanduser("~/.vscode-oss/extensions/unthrottled.doki-theme-*"),
                os.path.expanduser("~/.config/VSCodium/User/extensions/unthrottled.doki-theme-*"),
            ],
            "app_dirs": [
                os.path.expanduser("~/Applications/VSCodium/resources/app"),
                "/usr/share/vscodium/resources/app",
                "/opt/vscodium-bin/resources/app",
                "/usr/lib/vscodium/resources/app",
                "/usr/share/codium/resources/app",
            ],
        },
        {
            "kind": "code",
            "label": "VS Code",
            "procs": ("code",),
            "settings": os.path.expanduser("~/.config/Code/User/settings.json"),
            "ext_globs": [
                os.path.expanduser("~/.vscode/extensions/unthrottled.doki-theme-*"),
            ],
            "app_dirs": [
                "/usr/share/code/resources/app",
                "/opt/visual-studio-code/resources/app",
                os.path.expanduser("~/Applications/VSCode/resources/app"),
                "/usr/lib/code/resources/app",
            ],
        },
    ]
    running_comms: set[str] = set()
    try:
        for pid in os.listdir("/proc"):
            if pid.isdigit():
                try:
                    with open(f"/proc/{pid}/comm", "r", errors="ignore") as f:
                        running_comms.add(f.read().strip().lower())
                except OSError:
                    pass
    except OSError:
        pass

    best = None
    best_score = -1
    for c in candidates:
        app_dir = next((d for d in c["app_dirs"] if os.path.exists(os.path.join(d, "product.json"))), None)
        ext_dir = None
        for g in c["ext_globs"]:
            matches = sorted(glob.glob(g))
            if matches:
                ext_dir = matches[-1]
                break
        has_cfg = os.path.exists(c["settings"])
        is_run = any(p in running_comms for p in c["procs"])
        sc = (10 if is_run else 0) + (4 if ext_dir else 0) + (2 if app_dir else 0) + (1 if has_cfg else 0)
        if sc > best_score:
            best_score = sc
            best = {
                "kind": c["kind"],
                "label": c["label"],
                "settings": c["settings"],
                "ext_dir": ext_dir,
                "app_dir": app_dir,
            }
    if best is None or best_score <= 0:
        best = {
            "kind": "codium",
            "label": "VSCodium",
            "settings": candidates[0]["settings"],
            "ext_dir": None,
            "app_dir": None,
        }
    _IDE_ENV_CACHE = best
    return best


def _load_doki_themes() -> list[dict]:
    global _DOKI_THEMES_CACHE
    if _DOKI_THEMES_CACHE is not None:
        return _DOKI_THEMES_CACHE
    out: list[dict] = []
    try:
        ext_dir = detect_ide_env().get("ext_dir")
        if not ext_dir:
            _DOKI_THEMES_CACHE = []
            return []
        with open(os.path.join(ext_dir, "out", "DokiThemeDefinitions.js"), "r", encoding="utf-8") as f:
            defs_s = f.read()
        defs = json.loads(defs_s[defs_s.index("[") : defs_s.rindex("]") + 1])
        with open(os.path.join(ext_dir, "package.json"), "r", encoding="utf-8") as f:
            pkg = json.load(f)
        id_to_path = {
            t.get("id"): os.path.join(ext_dir, t.get("path", ""))
            for t in pkg.get("contributes", {}).get("themes", [])
        }
        for item in defs:
            td = item.get("themeDefinition", {})
            inf = td.get("information", {})
            tid = inf.get("id")
            tpath = id_to_path.get(tid)
            if not tid or not tpath or not os.path.exists(tpath):
                continue
            with open(tpath, "r", encoding="utf-8") as f:
                cols = json.load(f).get("colors", {})
            bg_rgb = hex_to_rgb(cols.get("editor.background"))
            ac_hex = (
                cols.get("activityBarBadge.background")
                or cols.get("button.background")
                or cols.get("textLink.foreground")
            )
            st_def = (td.get("stickers") or {}).get("default") or {}
            out.append({
                "id": tid,
                "name": inf.get("name", ""),
                "dark": bool(inf.get("dark", True)),
                "bg": bg_rgb,
                "accent": hex_to_rgb(ac_hex),
                "sticker_path": st_def.get("path", ""),
                "sticker_name": st_def.get("name", ""),
                "anchor": st_def.get("anchoring", "right"),
            })
    except Exception as exc:
        log.debug("Failed to load Doki themes: %s", exc)
    _DOKI_THEMES_CACHE = out
    return out


def sync_vscodium_doki_theme(raw_colors, cover_lum: float | None = None, trans_mode: str = "fade", trans_ms: int = 900) -> None:
    global _DOKI_LAST_ID, _DOKI_LIVE_CSS, _DOKI_BASE_CSS_CACHE
    _start_ws_server()
    ide = detect_ide_env()
    themes = _load_doki_themes()
    if not themes:
        return
    codium_cfg = ide["settings"]
    if not os.path.exists(codium_cfg):
        return

    pool = [t for t in themes if t["dark"]] or themes
    cov_hsv = [(c, colorsys.rgb_to_hsv(*c), i) for i, c in enumerate(raw_colors)]
    vivid_sorted = sorted(cov_hsv, key=lambda x: x[1][1] * (1.0 - 0.10 * x[2]), reverse=True)
    t_accent = vivid_sorted[0][0]
    t_accent2 = vivid_sorted[1][0] if len(vivid_sorted) > 1 else t_accent
    ah_cov, as_cov, _ = colorsys.rgb_to_hsv(*t_accent)
    ah2_cov, as2_cov, _ = colorsys.rgb_to_hsv(*t_accent2)

    t_main = raw_colors[0]
    th, ts, _ = colorsys.rgb_to_hsv(*t_main)
    tlum = cover_lum if cover_lum is not None else (0.299 * t_main[0] + 0.587 * t_main[1] + 0.114 * t_main[2])
    recent_set = set(_DOKI_RECENT_IDS)

    scored_fresh: list[tuple[float, dict]] = []
    scored_all: list[tuple[float, dict]] = []
    for t in pool:
        ac, bg = t["accent"], t["bg"]
        ah, asat, _ = colorsys.rgb_to_hsv(*ac)
        bh, bsat, _ = colorsys.rgb_to_hsv(*bg)

        d_ac1 = (t_accent[0] - ac[0]) ** 2 + (t_accent[1] - ac[1]) ** 2 + (t_accent[2] - ac[2]) ** 2
        d_ac2 = (t_accent2[0] - ac[0]) ** 2 + (t_accent2[1] - ac[1]) ** 2 + (t_accent2[2] - ac[2]) ** 2
        d_ac = min(d_ac1, d_ac2 * 1.15)

        if as_cov > 0.18 and asat > 0.15:
            dh1 = min(abs(ah_cov - ah), 1.0 - abs(ah_cov - ah))
            dh2 = min(abs(ah2_cov - ah), 1.0 - abs(ah2_cov - ah)) if as2_cov > 0.18 else dh1
            dh = min(dh1, dh2 * 1.15)
        elif as_cov > 0.18:
            dh = 0.22
        else:
            dh = 0.0

        d_bg = min((rc[0] - bg[0]) ** 2 + (rc[1] - bg[1]) ** 2 + (rc[2] - bg[2]) ** 2 for rc in raw_colors[:3])
        ref_h, ref_s = (th, ts) if ts > 0.18 else (ah_cov, as_cov)
        if ref_s > 0.18 and bsat > 0.16:
            bg_dh = min(abs(ref_h - bh), 1.0 - abs(ref_h - bh))
        elif ref_s > 0.28 and bsat <= 0.16:
            bg_dh = 0.14
        else:
            bg_dh = 0.0

        blum = 0.299 * bg[0] + 0.587 * bg[1] + 0.114 * bg[2]
        sc = d_ac * 1.35 + d_bg * 0.75 + (dh ** 2) * 2.4 + (bg_dh ** 2) * 2.2 + ((tlum * 0.35 - blum) ** 2) * 0.9
        scored_all.append((sc, t))
        if t["id"] not in recent_set:
            scored_fresh.append((sc, t))

    candidates = scored_fresh if scored_fresh else scored_all
    if not candidates:
        return
    candidates.sort(key=lambda item: item[0])
    best_sc = candidates[0][0]
    top = [t for sc, t in candidates[:4] if sc <= best_sc + 0.06]
    best = random.choice(top if top else [candidates[0][1]])
    if not best or best["id"] == _DOKI_LAST_ID:
        return
    _DOKI_LAST_ID = best["id"]
    _DOKI_RECENT_IDS.append(best["id"])

    if APP_SETTINGS.get("codium_doki_sync", True):
        try:
            with open(codium_cfg, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            if cfg.get("workbench.colorTheme") != best["id"]:
                cfg["workbench.colorTheme"] = best["id"]
                tmp = codium_cfg + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(cfg, f, ensure_ascii=False, indent=4)
                os.replace(tmp, codium_cfg)
        except Exception as exc:
            log.debug("Failed to update IDE colorTheme: %s", exc)

    app_dir = ide.get("app_dir")
    css_path = os.path.join(app_dir, "out", "vs", "workbench", "workbench.desktop.main.css") if app_dir else ""
    copy_path = (css_path + ".copy") if css_path else ""
    prod_path = os.path.join(app_dir, "product.json") if app_dir else ""
    if not (best["sticker_path"] and best["sticker_name"]):
        return
    try:
        cache_dir = os.path.join(CACHE_DIR, "doki")
        os.makedirs(cache_dir, exist_ok=True)
        st_file = os.path.join(cache_dir, "st_" + best["sticker_name"])
        wp_file = os.path.join(cache_dir, "wp_" + best["sticker_name"])
        hdrs = {"User-Agent": "cava-overlay/2.0"}
        if not os.path.exists(st_file):
            with urllib.request.urlopen(
                urllib.request.Request(f"https://doki.assets.unthrottled.io/stickers/vscode{best['sticker_path']}", headers=hdrs),
                timeout=10,
            ) as r, open(st_file, "wb") as f:
                f.write(r.read())
        if not os.path.exists(wp_file):
            with urllib.request.urlopen(
                urllib.request.Request(f"https://doki.assets.unthrottled.io/backgrounds/wallpapers/transparent/{best['sticker_name']}", headers=hdrs),
                timeout=10,
            ) as r, open(wp_file, "wb") as f:
                f.write(r.read())
        with open(st_file, "rb") as f:
            st_b64 = "data:image/png;base64," + base64.b64encode(f.read()).decode("ascii")
        with open(wp_file, "rb") as f:
            wp_b64 = "data:image/png;base64," + base64.b64encode(f.read()).decode("ascii")
        anchor = best.get("anchor") or "right"
        patch = f"""/* Background Image */
  [id="workbench.parts.editor"] .split-view-view .editor-container .editor-instance>.monaco-editor .overflow-guard>.monaco-scrollable-element>.monaco-editor-background{{background: none;}}
  [id="workbench.parts.editor"] .split-view-view .editor-container .editor-instance>.monaco-editor .overflow-guard>.monaco-scrollable-element::before,
  .overflow-guard,.tab,.settings-editor>.settings-body .settings-toc-container,.tabs-container,.monaco-pane-view,.composite.title,.editor-container,button.getting-started-category,div.header,.content,.monaco-select-box,.pane-header,.minimap-decorations-layer,.xterm-cursor-layer,.decorationsOverviewRuler,.monaco-workbench .part.editor>.content .editor-group-container>.title .tabs-breadcrumbs .breadcrumbs-control,.ref-tree,.head,.monaco-workbench .part.editor>.content .editor-group-container>.title .editor-actions,.welcomePageFocusElement
  {{background-image: url('{wp_b64}') !important;background-position: {anchor} !important;background-attachment: fixed !important;background-repeat: no-repeat !important;background-size: cover !important;}}
  .monaco-list.list_id_1 .monaco-list-rows,.settings-tree-container > .monaco-list > .monaco-scrollable-element > .monaco-list-rows,.monaco-list.list_id_2:not(.drop-target) .monaco-list-row:hover:not(.selected):not(.focused),.lines-content.monaco-editor-background,.overflow-guard > .margin,.overflow-guard > .margin > .margin-view-overlays,.monaco-workbench .part.panel > .content .monaco-editor .monaco-editor-background,[id="workbench.panel.repl"] *{{background-color: transparent !important;}}
  .quick-input-widget{{backdrop-filter: blur(5px) !important;}}
  .monaco-breadcrumbs{{background-color: #00000000 !important;}}
  [id="workbench.view.explorer"] .monaco-list-rows,[id="workbench.view.explorer"] .pane-header,[id="workbench.view.explorer"] .monaco-pane-view,[id="workbench.view.explorer"] .split-view-view,[id="workbench.view.explorer"] .monaco-tl-twistie,[id="terminal"] .pane-header,[id="terminal"] .monaco-pane-view,.explorer-folders-view > .monaco-list > .monaco-scrollable-element > .monaco-list-rows,.show-file-icons > .monaco-list > .monaco-scrollable-element > .monaco-list-rows,.extensions-list > .monaco-list > .monaco-scrollable-element > .monaco-list-rows,div.details .header-container .header{{background-color: #00000000 !important;background-image: none !important;border: none !important;}}
  .monaco-icon-label-container{{background: none !important;}}
  /* Stickers */
  body > .monaco-workbench > .monaco-grid-view > .monaco-grid-branch-node > .monaco-split-view2 > .split-view-container::after,
  body > .monaco-workbench > .monaco-grid-view > .monaco-grid-branch-node > .monaco-split-view2 > .monaco-scrollable-element > .split-view-container::after
  {{background-image: url('{st_b64}');content:'';pointer-events:none;position:absolute;z-index:100;width:100%;height:100%;background-repeat:no-repeat;opacity:1;background-position:bottom 28px right 16px;background-size:auto 220px;}}
  .monaco-workbench>.notifications-center,.notifications-toasts{{z-index: 9002 !important;}}
  .notification-toast{{backdrop-filter: blur(2px) !important;}}
  .monaco-workbench .part.editor.has-watermark>.content.empty .editor-group-container>.editor-group-letterpress,.part.editor>.content .editor-group-container .editor-group-watermark>.letterpress,.monaco-workbench .part.editor>.content .editor-group-container>.editor-group-watermark>.shortcuts>.watermark-box,.monaco-workbench .part.editor>.content.empty>.watermark>.watermark-box{{display: none !important;}}
  .monaco-workbench, .monaco-workbench .part, .monaco-editor, .monaco-editor-background, .tabs-container, .tab {{transition: background-color 0.7s ease, color 0.45s ease, border-color 0.55s ease !important;}}
"""
        payload_msg = json.dumps({
            "type": "theme",
            "css": patch,
            "mode": trans_mode,
            "ms": int(max(250, min(2500, trans_ms))),
        })
        _DOKI_LIVE_CSS = payload_msg
        _enqueue_ws(payload_msg, is_eq=False)
        if css_path and prod_path and os.path.exists(css_path) and os.path.exists(prod_path) and os.access(css_path, os.W_OK):
            if not os.path.exists(copy_path):
                with open(css_path, "r", encoding="utf-8") as src, open(copy_path, "w", encoding="utf-8") as dst:
                    dst.write(src.read())
            if _DOKI_BASE_CSS_CACHE is None:
                with open(copy_path, "r", encoding="utf-8") as f:
                    _DOKI_BASE_CSS_CACHE = f.read()
            new_css = _DOKI_BASE_CSS_CACHE + "\n" + patch
            with open(css_path, "w", encoding="utf-8") as f:
                f.write(new_css)
            new_sum = base64.b64encode(hashlib.sha256(new_css.encode("utf-8")).digest()).decode("ascii").rstrip("=")
            with open(prod_path, "r", encoding="utf-8") as f:
                pd = json.load(f)
            if "checksums" in pd:
                pd["checksums"]["vs/workbench/workbench.desktop.main.css"] = new_sum
                tmp_p = prod_path + ".tmp"
                with open(tmp_p, "w", encoding="utf-8") as f:
                    json.dump(pd, f, indent=2)
                os.replace(tmp_p, prod_path)
    except Exception as exc:
        log.debug("Doki theme sync failed: %s", exc)
