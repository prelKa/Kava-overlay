(function () {
  var wpTimer = null;
  var latestEq = null;
  var dispBars = [];
  var rafRunning = false;
  var idePrefs = { sticker_enabled: true, sticker_size: 220, wp_enabled: true };

  function ensureStyle(id) {
    var el = document.getElementById(id);
    if (!el) {
      el = document.createElement("style");
      el.id = id;
      document.head.appendChild(el);
    }
    return el;
  }

  function ensureVeil() {
    var v = document.getElementById("doki-wp-veil");
    if (!v && document.body) {
      v = document.createElement("div");
      v.id = "doki-wp-veil";
      v.style.position = "fixed";
      v.style.inset = "0";
      v.style.pointerEvents = "none";
      v.style.zIndex = "92";
      v.style.background = "var(--vscode-editor-background, #14141c)";
      v.style.opacity = "0";
      v.style.transition = "opacity 0.55s cubic-bezier(0.22, 1, 0.36, 1)";
      document.body.appendChild(v);
    }
    return v;
  }

  function ensureStickerImg() {
    var img = document.getElementById("doki-sticker-img");
    if (!img && document.body) {
      img = document.createElement("img");
      img.id = "doki-sticker-img";
      img.style.position = "fixed";
      img.style.right = "16px";
      img.style.bottom = "28px";
      img.style.height = "220px";
      img.style.width = "auto";
      img.style.pointerEvents = "none";
      img.style.zIndex = "100";
      img.style.opacity = "0";
      img.style.transition = "opacity 0.85s cubic-bezier(0.22, 1, 0.36, 1), transform 0.85s cubic-bezier(0.22, 1, 0.36, 1)";
      document.body.appendChild(img);
    }
    return img;
  }

  function ensureCanvas() {
    var host = document.querySelector(".part.editor");
    var c = document.getElementById("doki-eq-canvas");
    if (c && host && c.parentElement !== host) {
      host.appendChild(c);
    }
    if (!c && host) {
      c = document.createElement("canvas");
      c.id = "doki-eq-canvas";
      c.style.position = "absolute";
      c.style.left = "0";
      c.style.bottom = "0";
      c.style.width = "100%";
      c.style.pointerEvents = "none";
      c.style.zIndex = "1";
      host.appendChild(c);
    }
    if (c) c.style.zIndex = "1";
    var ls = document.getElementById("doki-eq-layer-style");
    if (ls) ls.remove();
    return c;
  }

  function lerpColor(stops, t, alpha) {
    var a = stops[0], b = stops[1] || a, c = stops[2] || b;
    var p = t <= 0.5 ? t * 2 : (t - 0.5) * 2;
    var s0 = t <= 0.5 ? a : b;
    var s1 = t <= 0.5 ? b : c;
    var r = Math.round((s0[0] + (s1[0] - s0[0]) * p) * 255);
    var g = Math.round((s0[1] + (s1[1] - s0[1]) * p) * 255);
    var bl = Math.round((s0[2] + (s1[2] - s0[2]) * p) * 255);
    return alpha !== undefined ? ("rgba(" + r + "," + g + "," + bl + "," + alpha + ")") : ("rgb(" + r + "," + g + "," + bl + ")");
  }

  function startTransform(mode) {
    if (mode === "keynote_zoom") return "scale(1.06)";
    if (mode === "parallax_up") return "translateY(22px)";
    if (mode === "p5_cut") return "skewX(-5deg) translateX(28px)";
    if (mode && mode.indexOf("parallax") === 0) return "translateX(24px)";
    return "translateY(8px) scale(0.98)";
  }

  function applyThemeSmooth(msg) {
    var css = (msg.css || "") +
      "\nbody > .monaco-workbench > .monaco-grid-view > .monaco-grid-branch-node > .monaco-split-view2 > .split-view-container::after,\nbody > .monaco-workbench > .monaco-grid-view > .monaco-grid-branch-node > .monaco-split-view2 > .monaco-scrollable-element > .split-view-container::after { content: none !important; display: none !important; }";
    var stMatch = css.match(/url\('(data:image\/png;base64,[^']+)'\);content:''/);
    var stSrc = stMatch ? stMatch[1] : "";
    var ms = Math.max(450, Math.min(1800, msg.ms || 900));

    var veil = ensureVeil();
    var img = ensureStickerImg();
    if (wpTimer) clearTimeout(wpTimer);

    if (veil) {
      veil.style.transition = "opacity 0.13s ease-out";
      veil.style.opacity = "0.72";
    }
    if (img && img.src) {
      img.style.transition = "opacity 0.13s ease-out, transform 0.13s ease-out";
      img.style.opacity = "0";
      img.style.transform = "scale(0.96)";
    }

    wpTimer = setTimeout(function () {
      ensureStyle("doki-live-style").textContent = css;
      applyIdePrefs(idePrefs);
      if (veil) {
        veil.style.transition = "opacity " + ms + "ms cubic-bezier(0.22, 1, 0.36, 1)";
        veil.style.opacity = "0";
      }
      if (img && stSrc) {
        img.style.transition = "none";
        img.style.opacity = "0";
        img.style.transform = startTransform(msg.mode || "fade");
        img.src = stSrc;
        void img.offsetWidth;
        img.style.transition = "opacity " + ms + "ms cubic-bezier(0.22, 1, 0.36, 1), transform " + ms + "ms cubic-bezier(0.22, 1, 0.36, 1)";
        img.style.opacity = idePrefs.sticker_enabled ? "1" : "0";
        img.style.transform = "none";
      }
    }, 130);
  }

  function renderEqFrame() {
    if (!latestEq) {
      rafRunning = false;
      return;
    }
    var msg = latestEq;
    var c = ensureCanvas();
    if (!c) {
      requestAnimationFrame(renderEqFrame);
      return;
    }
    var vis = msg.vis || 0;
    var raw = msg.bars || [];
    if (dispBars.length !== raw.length) {
      dispBars = raw.slice();
    } else {
      for (var d = 0; d < raw.length; d++) {
        dispBars[d] += (raw[d] - dispBars[d]) * 0.26;
      }
    }

    var ed = document.querySelector(".part.editor");
    var rect = ed ? ed.getBoundingClientRect() : null;
    if (!rect || rect.width < 40 || rect.height < 60 || vis <= 0.01 || !dispBars.length) {
      c.style.display = "none";
      if (vis > 0.01) {
        requestAnimationFrame(renderEqFrame);
      } else {
        rafRunning = false;
      }
      return;
    }
    c.style.display = "block";
    var dpr = Math.min(2, window.devicePixelRatio || 1);
    var w = Math.round(rect.width);
    var h = Math.round(Math.min(Math.max(40, msg.ide_h || msg.h * 0.45), rect.height * 0.35));
    if (c.width !== Math.round(w * dpr)) c.width = Math.round(w * dpr);
    if (c.height !== Math.round(h * dpr)) c.height = Math.round(h * dpr);
    var hPx = h + "px";
    if (c.style.height !== hPx) c.style.height = hPx;

    var ctx = c.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    ctx.save();

    var n = Math.max(16, Math.min(dispBars.length, msg.n || 72));
    var vals = [];
    for (var i = 0; i < n; i++) {
      var idx = Math.floor(i * (dispBars.length - 1) / Math.max(1, n - 1));
      vals.push(dispBars[idx]);
    }
    var stops = msg.stops || [[0.7, 0.5, 0.9], [0.5, 0.7, 0.95], [0.9, 0.5, 0.7]];
    var step = w / n;
    var gap = Math.max(0.08, Math.min(0.75, msg.gap || 0.35));
    var barW = Math.max(2, step * (1 - gap));
    var style = msg.style || "bars";

    if (style === "wave" || style === "line" || style === "ribbon") {
      var svals = vals.slice();
      for (var pass = 0; pass < 3; pass++) {
        var next = [];
        for (var j = 0; j < svals.length; j++) {
          var l = svals[Math.max(0, j - 1)];
          var m = svals[j];
          var r = svals[Math.min(svals.length - 1, j + 1)];
          next.push(l * 0.25 + m * 0.5 + r * 0.25);
        }
        svals = next;
      }
      var pts = [[0, h - Math.max(2, svals[0] * (h - 4))]];
      for (var k = 0; k < svals.length; k++) {
        pts.push([k * step + step * 0.5, h - Math.max(2, svals[k] * (h - 4))]);
      }
      pts.push([w, h - Math.max(2, svals[svals.length - 1] * (h - 4))]);
      var op = (typeof msg.ide_op === "number" ? msg.ide_op : 0.22);
      var gr = ctx.createLinearGradient(0, 0, w, 0);
      gr.addColorStop(0, lerpColor(stops, 0, op * vis));
      gr.addColorStop(0.5, lerpColor(stops, 0.5, op * vis));
      gr.addColorStop(1, lerpColor(stops, 1, op * vis));
      var sop = Math.min(0.85, op * 1.9);
      var gs = ctx.createLinearGradient(0, 0, w, 0);
      gs.addColorStop(0, lerpColor(stops, 0, sop * vis));
      gs.addColorStop(0.5, lerpColor(stops, 0.5, sop * vis));
      gs.addColorStop(1, lerpColor(stops, 1, sop * vis));

      function traceSpline(points) {
        ctx.beginPath();
        ctx.moveTo(points[0][0], points[0][1]);
        for (var p = 0; p < points.length - 1; p++) {
          var p0 = points[Math.max(0, p - 1)];
          var p1 = points[p];
          var p2 = points[p + 1];
          var p3 = points[Math.min(points.length - 1, p + 2)];
          ctx.bezierCurveTo(
            p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6,
            p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6,
            p2[0], p2[1]
          );
        }
      }

      if (style === "ribbon") {
        var pts2 = pts.map(function (pt, idx) {
          return [pt[0], Math.max(0, Math.min(h, pt[1] - 12 * (0.4 + 0.6 * Math.sin(idx * 0.22))))];
        });
        traceSpline(pts2);
        ctx.lineTo(w, h);
        ctx.lineTo(0, h);
        ctx.closePath();
        ctx.fillStyle = gr;
        ctx.fill();
      }
      if (style === "wave" || style === "ribbon") {
        traceSpline(pts);
        ctx.lineTo(w, h);
        ctx.lineTo(0, h);
        ctx.closePath();
        ctx.fillStyle = gr;
        ctx.fill();
      }
      traceSpline(pts);
      ctx.lineWidth = style === "line" ? 2.4 : 1.6;
      ctx.strokeStyle = gs;
      ctx.stroke();
      ctx.restore();
      requestAnimationFrame(renderEqFrame);
      return;
    }

    ctx.globalAlpha = (typeof msg.ide_op === "number" ? msg.ide_op : 0.22) * vis;
    for (var bi = 0; bi < n; bi++) {
      var v = vals[bi];
      if (v <= 0.005) continue;
      var bh = Math.max(3, v * (h - 4));
      var x = bi * step + (step - barW) * 0.5;
      ctx.fillStyle = lerpColor(stops, bi / Math.max(1, n - 1));
      if (style === "dots") {
        var dr = Math.max(2, Math.min(barW * 0.55, 6));
        ctx.beginPath();
        ctx.arc(x + barW * 0.5, h - bh + dr, dr, 0, Math.PI * 2);
        ctx.fill();
      } else if (style === "capsules") {
        var ch = Math.max(barW, bh * 0.65);
        var rad = Math.min(barW * 0.5, ch * 0.5);
        ctx.beginPath();
        ctx.roundRect(x, h - bh, barW, ch, rad);
        ctx.fill();
      } else if (style === "mirror") {
        var mh = Math.max(3, bh * 0.68);
        var eh = Math.max(2, bh * 0.30);
        var midY = h - h * 0.32;
        var mr = Math.min(barW * 0.45, eh * 0.5);
        ctx.beginPath();
        ctx.roundRect(x, midY - mh, barW, mh, mr);
        ctx.fill();
        ctx.save();
        ctx.globalAlpha *= 0.36;
        ctx.beginPath();
        ctx.roundRect(x, midY + 3, barW, eh, mr);
        ctx.fill();
        ctx.restore();
      } else if (style === "led") {
        var segH = Math.max(3, Math.min(7, h / 18));
        var segGap = Math.max(2, segH * 0.45);
        var pitch = segH + segGap;
        var nSeg = Math.max(1, Math.floor(bh / pitch));
        for (var si = 0; si < nSeg; si++) {
          ctx.fillRect(x, h - (si + 1) * pitch + segGap, barW, segH);
        }
      } else if (style === "peaks") {
        var stemW = Math.max(1.5, Math.min(3, barW * 0.28));
        ctx.save();
        ctx.globalAlpha *= 0.48;
        ctx.fillRect(x + (barW - stemW) * 0.5, h - bh + 4, stemW, Math.max(2, bh - 4));
        ctx.restore();
        ctx.fillRect(x, h - bh, barW, 3);
      } else if (style === "blocks") {
        var bgrad = ctx.createLinearGradient(0, h, 0, h - bh);
        bgrad.addColorStop(0, lerpColor(stops, bi / Math.max(1, n - 1), 0.48));
        bgrad.addColorStop(1, lerpColor(stops, bi / Math.max(1, n - 1), 0.98));
        ctx.fillStyle = bgrad;
        ctx.fillRect(x, h - bh, barW, bh);
      } else {
        var br = Math.min(barW * 0.45, bh * 0.5);
        var rgrad = ctx.createLinearGradient(0, h, 0, h - bh);
        rgrad.addColorStop(0, lerpColor(stops, bi / Math.max(1, n - 1), 0.48));
        rgrad.addColorStop(1, lerpColor(stops, bi / Math.max(1, n - 1), 0.98));
        ctx.fillStyle = rgrad;
        ctx.beginPath();
        ctx.roundRect(x, h - bh, barW, bh, [br, br, 0, 0]);
        ctx.fill();
      }
    }
    ctx.restore();
    requestAnimationFrame(renderEqFrame);
  }

  function applyIdePrefs(msg) {
    if (typeof msg.sticker_enabled === "boolean") idePrefs.sticker_enabled = msg.sticker_enabled;
    if (typeof msg.sticker_size === "number") idePrefs.sticker_size = msg.sticker_size;
    if (typeof msg.wp_enabled === "boolean") idePrefs.wp_enabled = msg.wp_enabled;
    var img = document.getElementById("doki-sticker-img");
    if (img) {
      img.style.display = idePrefs.sticker_enabled ? "block" : "none";
      img.style.height = idePrefs.sticker_size + "px";
    }
    var st = ensureStyle("doki-ide-prefs-style");
    var css = "";
    if (!idePrefs.wp_enabled) {
      css += "\nbody .monaco-workbench .overflow-guard, body .monaco-workbench .editor-container, body .monaco-workbench .tabs-container, body .monaco-workbench .tab, body .monaco-workbench .monaco-pane-view, body .monaco-workbench .composite.title, body .monaco-workbench .content, body .monaco-workbench .pane-header, body .monaco-workbench [id=\"workbench.parts.editor\"] .split-view-view .editor-container .editor-instance > .monaco-editor .overflow-guard > .monaco-scrollable-element::before { background-image: none !important; }";
    }
    if (!idePrefs.sticker_enabled) {
      css += "\nbody > .monaco-workbench > .monaco-grid-view > .monaco-grid-branch-node > .monaco-split-view2 > .split-view-container::after, body > .monaco-workbench > .monaco-grid-view > .monaco-grid-branch-node > .monaco-split-view2 > .monaco-scrollable-element > .split-view-container::after { content: none !important; display: none !important; }";
    }
    st.textContent = css;
    if (st.parentNode) st.parentNode.appendChild(st);
  }

  function connect() {
    try {
      var ws = new WebSocket("ws://127.0.0.1:47891");
      ws.onmessage = function (ev) {
        if (!ev.data) return;
        try {
          var msg = JSON.parse(ev.data);
          if (msg.type === "theme") {
            applyThemeSmooth(msg);
          } else if (msg.type === "ide_prefs") {
            applyIdePrefs(msg);
          } else if (msg.type === "eq") {
            latestEq = msg;
            if (!rafRunning) {
              rafRunning = true;
              requestAnimationFrame(renderEqFrame);
            }
          }
        } catch (_) {}
      };
      ws.onclose = function () { setTimeout(connect, 3000); };
      ws.onerror = function () { try { ws.close(); } catch (_) {} };
    } catch (_) {
      setTimeout(connect, 3000);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", connect);
  } else {
    connect();
  }
})();
