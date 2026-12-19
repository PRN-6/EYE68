/* EYE68 Pixel Terminal Site — Interactive ASCII Eye, Roaming Cursor FX,
   Virtual Cursor Ring, Live 4x4 Grid Simulator & Utility Controls. */

(function () {
  "use strict";

  const reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const isTouch = window.matchMedia && window.matchMedia("(pointer: coarse)").matches;

  const store = {
    get(key, fallback) {
      try {
        const v = localStorage.getItem(key);
        return v === null ? fallback : v === "1";
      } catch (_err) {
        return fallback;
      }
    },
    set(key, val) {
      try {
        localStorage.setItem(key, val ? "1" : "0");
      } catch (_err) {
        /* ignore */
      }
    },
  };

  let fxEnabled = store.get("eye68_fx", !reducedMotion);
  let glowEnabled = store.get("eye68_glow", true);

  function applyModes() {
    document.body.classList.toggle("grid-glow-off", !glowEnabled);
    const fxBtn = document.querySelector("[data-toggle-fx]");
    const glowBtn = document.querySelector("[data-toggle-crt]");
    if (fxBtn) {
      fxBtn.textContent = fxEnabled ? "ASCII FX: ON" : "ASCII FX: OFF";
      fxBtn.classList.toggle("on", fxEnabled);
    }
    if (glowBtn) {
      glowBtn.textContent = glowEnabled ? "GLOW: ON" : "GLOW: OFF";
      glowBtn.classList.toggle("on", glowEnabled);
    }
    const ring = document.getElementById("pixel-cursor-ring");
    if (ring && (!fxEnabled || isTouch)) ring.style.opacity = "0";
  }

  document.addEventListener("DOMContentLoaded", () => {
    // Inject shared FX canvas & #D4FF00 cursor ring once.
    const canvas = document.createElement("canvas");
    canvas.id = "ascii-fx-canvas";
    document.body.appendChild(canvas);

    const ring = document.createElement("div");
    ring.id = "pixel-cursor-ring";
    document.body.appendChild(ring);

    const ctx = canvas.getContext("2d");
    let vw = window.innerWidth;
    let vh = window.innerHeight;
    function resizeCanvas() {
      vw = window.innerWidth;
      vh = window.innerHeight;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.floor(vw * dpr);
      canvas.height = Math.floor(vh * dpr);
      canvas.style.width = vw + "px";
      canvas.style.height = vh + "px";
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    resizeCanvas();
    window.addEventListener("resize", resizeCanvas);

    // Navbar toggles.
    document.querySelectorAll("[data-toggle-fx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        fxEnabled = !fxEnabled;
        store.set("eye68_fx", fxEnabled);
        applyModes();
      });
    });
    document.querySelectorAll("[data-toggle-crt]").forEach((btn) => {
      btn.addEventListener("click", () => {
        glowEnabled = !glowEnabled;
        store.set("eye68_glow", glowEnabled);
        applyModes();
      });
    });
    applyModes();

    // Roaming developer ASCII particles + cursor ring follower.
    const GLYPHS = ["+", "·", "x", "0", "1", "▸", "░", "▒", "*", ":"];
    const TAGS = ["EYE68", "R2C3", "0px", "LOCK", "UIA", "ONNX", "60Hz", "1€", "OK"];
    const particles = [];
    let mx = vw * 0.5;
    let my = vh * 0.4;
    let rx = mx;
    let ry = my;
    let lastSpawnX = mx;
    let lastSpawnY = my;
    let cursorSeen = false;
    let spawnCount = 0;

    function spawnGlyph(x, y, burst) {
      if (!fxEnabled || reducedMotion) return;
      const isTag = !burst && spawnCount % 22 === 0;
      const ch = isTag
        ? TAGS[Math.floor(Math.random() * TAGS.length)]
        : GLYPHS[Math.floor(Math.random() * GLYPHS.length)];
      const angle = Math.random() * Math.PI * 2;
      const speed = burst ? 0.9 + Math.random() * 2.2 : 0.25 + Math.random() * 0.7;
      particles.push({
        x,
        y,
        vx: Math.cos(angle) * speed,
        vy: Math.sin(angle) * speed - (burst ? 0.6 : 0.35),
        ch,
        isTag,
        life: 1.0,
        decay: burst ? 0.028 : 0.019 + Math.random() * 0.015,
        color: Math.random() < 0.72 ? "#D4FF00" : Math.random() < 0.5 ? "#00E5FF" : "#5EFF8B",
      });
      if (particles.length > 90) particles.shift();
      spawnCount++;
    }

    const telemXY = document.getElementById("telem-xy");
    const telemCell = document.getElementById("telem-cell");
    const telemState = document.getElementById("telem-state");

    window.addEventListener("pointermove", (e) => {
      mx = e.clientX;
      my = e.clientY;
      cursorSeen = true;
      if (fxEnabled && !isTouch) ring.style.opacity = "0.9";
      const dist = Math.hypot(mx - lastSpawnX, my - lastSpawnY);
      if (dist > 22) {
        spawnGlyph(mx, my, false);
        lastSpawnX = mx;
        lastSpawnY = my;
      }
      if (telemXY) telemXY.textContent = `${Math.round(mx)},${Math.round(my)}`;
      if (telemCell) {
        const col = Math.min(4, Math.max(1, Math.floor((mx / Math.max(vw, 1)) * 4) + 1));
        const row = Math.min(4, Math.max(1, Math.floor((my / Math.max(vh, 1)) * 4) + 1));
        telemCell.textContent = `R${row}C${col}`;
      }
    });

    window.addEventListener("pointerdown", (e) => {
      ring.classList.add("is-clicking");
      for (let i = 0; i < 8; i++) spawnGlyph(e.clientX, e.clientY, true);
      if (telemState) telemState.textContent = "PULSE";
      setTimeout(() => {
        ring.classList.remove("is-clicking");
        if (telemState) telemState.textContent = "LOCKED";
      }, 180);
    });

    window.addEventListener("pointerleave", () => {
      ring.style.opacity = "0";
    });

    // Interactive ASCII Eye in Hero (tracks mouse live + blinks!)
    const eyeEl = document.getElementById("ascii-eye");
    let blinking = false;
    function renderAsciiEye(normX, normY, isBlink) {
      if (!eyeEl) return;
      if (isBlink) {
        eyeEl.textContent = [
          "            ╔══════════════════════════════╗",
          "            ║                              ║",
          "            ║      ▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄      ║",
          "            ║   ▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓   ║",
          "            ║   ─────── [ BLINK ] ──────   ║",
          "            ║   ▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓   ║",
          "            ║      ▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀      ║",
          "            ║                              ║",
          "            ╚══════════════════════════════╝",
        ].join("\n");
        return;
      }

      // 29 x 7 eye interior with dynamic iris & pupil center
      const W = 31;
      const H = 9;
      const ix = Math.round(W / 2 - 0.5 + normX * 6.5);
      const iy = Math.round(H / 2 - 0.5 + normY * 1.4);
      const lines = [];
      for (let y = 0; y < H; y++) {
        let row = "";
        for (let x = 0; x < W; x++) {
          const nx = (x - (W - 1) / 2) / ((W - 1) / 2);
          const ny = (y - (H - 1) / 2) / ((H - 1) / 2);
          // Almond eyelid boundary
          const lid = 1.0 - nx * nx;
          if (Math.abs(ny) > lid * 1.05 + 0.02) {
            row += " ";
          } else if (Math.abs(Math.abs(ny) - lid) < 0.22 && Math.abs(nx) < 0.96) {
            row += ny < 0 ? "▀" : "▄";
          } else {
            const dx = (x - ix) / 1.85;
            const dy = y - iy;
            const d = Math.hypot(dx, dy);
            if (d < 0.85) row += "◉";
            else if (d < 1.65) row += "█";
            else if (d < 2.55) row += "▓";
            else if (d < 3.4) row += "▒";
            else row += "░";
          }
        }
        lines.push("          " + row);
      }
      eyeEl.textContent = lines.join("\n");
    }

    if (eyeEl) {
      renderAsciiEye(0, 0, false);
      eyeEl.closest(".ascii-eye-panel")?.addEventListener("click", () => {
        blinking = true;
        renderAsciiEye(0, 0, true);
        setTimeout(() => {
          blinking = false;
        }, 200);
      });
      setInterval(() => {
        if (!fxEnabled || blinking) return;
        blinking = true;
        renderAsciiEye(0, 0, true);
        setTimeout(() => {
          blinking = false;
        }, 160);
      }, 4200);
    }

    function loop() {
      ctx.clearRect(0, 0, vw, vh);
      if (fxEnabled && cursorSeen && !isTouch) {
        rx += (mx - rx) * 0.24;
        ry += (my - ry) * 0.24;
        ring.style.transform = `translate3d(${rx.toFixed(1)}px, ${ry.toFixed(1)}px, 0)`;
      }

      if (fxEnabled && particles.length > 0) {
        ctx.font = "500 10.5px 'JetBrains Mono', monospace";
        for (let i = particles.length - 1; i >= 0; i--) {
          const p = particles[i];
          p.x += p.vx;
          p.y += p.vy;
          p.life -= p.decay;
          if (p.life <= 0) {
            particles.splice(i, 1);
            continue;
          }
          ctx.globalAlpha = Math.max(0, p.life * 0.42);
          ctx.fillStyle = p.color;
          ctx.fillText(p.ch, p.x, p.y);
        }
        ctx.globalAlpha = 1;
      }

      if (eyeEl && !blinking) {
        const rect = eyeEl.getBoundingClientRect();
        const cx = rect.left + rect.width * 0.5;
        const cy = rect.top + rect.height * 0.5;
        const nx = Math.max(-1, Math.min(1, (mx - cx) / 360));
        const ny = Math.max(-1, Math.min(1, (my - cy) / 260));
        renderAsciiEye(nx, ny, false);
      }

      requestAnimationFrame(loop);
    }
    requestAnimationFrame(loop);

    // Copy buttons for developer command blocks.
    document.querySelectorAll(".code-block").forEach((block) => {
      const pre = block.querySelector("pre");
      if (!pre || block.querySelector(".copy-btn")) return;
      const btn = document.createElement("button");
      btn.className = "copy-btn";
      btn.type = "button";
      btn.textContent = "COPY";
      btn.addEventListener("click", () => {
        const text = pre.innerText.trim();
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(
            () => {
              btn.textContent = "OK!";
              setTimeout(() => (btn.textContent = "COPY"), 1100);
            },
            () => {
              btn.textContent = "ERR";
              setTimeout(() => (btn.textContent = "COPY"), 1100);
            }
          );
        }
      });
      block.appendChild(btn);
    });

    // Scroll reveal + pixel bar fills.
    const revealEls = document.querySelectorAll(".reveal, .bar-fill");
    if ("IntersectionObserver" in window && !reducedMotion) {
      const io = new IntersectionObserver(
        (entries) => {
          entries.forEach((entry) => {
            if (!entry.isIntersecting) return;
            if (entry.target.classList.contains("reveal")) {
              entry.target.classList.add("in-view");
            }
            if (entry.target.classList.contains("bar-fill")) {
              const targetW = entry.target.getAttribute("data-fill") || "0%";
              entry.target.style.width = targetW;
            }
            io.unobserve(entry.target);
          });
        },
        { threshold: 0.14 }
      );
      revealEls.forEach((el) => io.observe(el));
    } else {
      revealEls.forEach((el) => {
        el.classList.add("in-view");
        if (el.classList.contains("bar-fill")) {
          el.style.width = el.getAttribute("data-fill") || "0%";
        }
      });
    }

    // Interactive 4x4 Invisible Grid Snap Simulator (index.html / features.html)
    const sim = document.getElementById("grid-sim");
    if (sim) {
      const labels = [
        ["File", "Edit"], ["View", "Run"], ["Docs", "Diff"], ["Min", "Close"],
        ["Tree", "Open"], ["Find", "Test"], ["Tab1", "Tab2"], ["Side", "Gear"],
        ["Eye", "Pose"], ["1€", "Snap"], ["Log", "JSON"], ["Pin", "Clip"],
        ["Tray", "Keys"], ["Build", "CI"], ["Help", "Info"], ["Exit", "Save"],
      ];
      const cellEls = [];
      for (let i = 0; i < 16; i++) {
        const r = Math.floor(i / 4) + 1;
        const c = (i % 4) + 1;
        const cell = document.createElement("div");
        cell.className = "sim-cell";
        const tag = document.createElement("span");
        tag.className = "sim-cell-tag";
        tag.textContent = `R${r}C${c}`;
        cell.appendChild(tag);
        labels[i].forEach((lbl, j) => {
          const item = document.createElement("span");
          item.className = "sim-item";
          item.innerHTML = `<span class="num">${j + 1}</span>${lbl}`;
          cell.appendChild(item);
        });
        sim.appendChild(cell);
        cellEls.push(cell);
      }

      const simCircle = document.createElement("div");
      simCircle.className = "sim-circle";
      sim.appendChild(simCircle);

      const simVC = document.createElement("div");
      simVC.className = "sim-vcursor";
      sim.appendChild(simVC);

      const outCell = document.getElementById("sim-active-cell");
      const outMode = document.getElementById("sim-mode-status");
      const outSel = document.getElementById("sim-selected-item");
      const btnGridVis = document.getElementById("sim-toggle-grid");
      const btnCircVis = document.getElementById("sim-toggle-circle");
      const btnPinch = document.getElementById("sim-pinch-btn");

      let showGrid = false; // Match EYE68's invisible-by-default grid!
      let showCircle = false;
      let activeIdx = 5;
      let selItemIdx = -1;
      let curX = 0;
      let curY = 0;
      let targetX = 0;
      let targetY = 0;

      sim.classList.add("grid-hidden", "circle-hidden");

      function updateSimButtons() {
        if (btnGridVis) {
          btnGridVis.textContent = showGrid ? "GRID: VISIBLE" : "GRID: HIDDEN";
          btnGridVis.classList.toggle("on", showGrid);
        }
        if (btnCircVis) {
          btnCircVis.textContent = showCircle ? "CIRCLE: VISIBLE" : "CIRCLE: HIDDEN";
          btnCircVis.classList.toggle("on", showCircle);
        }
        if (outMode) {
          outMode.textContent = showGrid || showCircle ? "DEBUG OVERLAY" : "INVISIBLE DEFAULT";
        }
      }

      function focusCell(idx) {
        if (idx === activeIdx && cellEls[idx].classList.contains("active")) return;
        cellEls.forEach((el, k) => {
          el.classList.toggle("active", k === idx);
          el.querySelectorAll(".sim-item").forEach((it) => it.classList.remove("selected"));
        });
        activeIdx = idx;
        selItemIdx = -1;
        const r = Math.floor(idx / 4) + 1;
        const c = (idx % 4) + 1;
        if (outCell) outCell.textContent = `R${r}C${c}`;
        if (outSel) outSel.textContent = "— (click / press Pinch)";
        const cellRect = cellEls[idx].getBoundingClientRect();
        const simRect = sim.getBoundingClientRect();
        targetX = cellRect.left - simRect.left + cellRect.width * 0.5;
        targetY = cellRect.top - simRect.top + cellRect.height * 0.5;
      }

      function pinchStep() {
        const items = cellEls[activeIdx].querySelectorAll(".sim-item");
        if (!items.length) return;
        selItemIdx = (selItemIdx + 1) % items.length;
        items.forEach((it, j) => it.classList.toggle("selected", j === selItemIdx));
        const activeIt = items[selItemIdx];
        const ir = activeIt.getBoundingClientRect();
        const sr = sim.getBoundingClientRect();
        targetX = ir.left - sr.left + ir.width * 0.5;
        targetY = ir.top - sr.top + ir.height * 0.5;
        if (outSel) outSel.textContent = `[${selItemIdx + 1}] ${labels[activeIdx][selItemIdx]}`;
      }

      if (btnGridVis) {
        btnGridVis.addEventListener("click", () => {
          showGrid = !showGrid;
          sim.classList.toggle("grid-hidden", !showGrid);
          updateSimButtons();
        });
      }
      if (btnCircVis) {
        btnCircVis.addEventListener("click", () => {
          showCircle = !showCircle;
          sim.classList.toggle("circle-hidden", !showCircle);
          updateSimButtons();
        });
      }
      if (btnPinch) {
        btnPinch.addEventListener("click", pinchStep);
      }

      sim.addEventListener("pointermove", (e) => {
        const sr = sim.getBoundingClientRect();
        const lx = e.clientX - sr.left;
        const ly = e.clientY - sr.top;
        simCircle.style.left = lx + "px";
        simCircle.style.top = ly + "px";
        simCircle.style.opacity = "1";
        const col = Math.min(3, Math.max(0, Math.floor((lx / Math.max(sr.width, 1)) * 4)));
        const row = Math.min(3, Math.max(0, Math.floor((ly / Math.max(sr.height, 1)) * 4)));
        focusCell(row * 4 + col);
      });
      sim.addEventListener("pointerleave", () => {
        simCircle.style.opacity = "0";
      });
      sim.addEventListener("click", pinchStep);

      // Smoothstep-feel glide loop for the mini #D4FF00 virtual cursor inside simulator.
      setTimeout(() => {
        focusCell(5);
        curX = targetX;
        curY = targetY;
      }, 40);
      function simLoop() {
        curX += (targetX - curX) * 0.14;
        curY += (targetY - curY) * 0.14;
        simVC.style.left = curX.toFixed(1) + "px";
        simVC.style.top = curY.toFixed(1) + "px";
        requestAnimationFrame(simLoop);
      }
      requestAnimationFrame(simLoop);
      updateSimButtons();
    }

    // Resolve the newest GitHub Release (including pre-releases) so download links never 404
    // on /releases/latest and always point straight to EYE68-Setup-x64.exe when published.
    const releaseLinks = document.querySelectorAll("[data-latest-release]");
    if (releaseLinks.length > 0 && typeof window.fetch === "function") {
      fetch("https://api.github.com/repos/PRN-6/EYE/releases?per_page=1", {
        headers: { Accept: "application/vnd.github+json" },
      })
        .then((res) => (res.ok ? res.json() : null))
        .then((releases) => {
          if (!Array.isArray(releases) || releases.length === 0) return;
          const rel = releases[0];
          const assets = Array.isArray(rel.assets) ? rel.assets : [];
          const exe = assets.find((a) => /EYE68-Setup-x64\.exe$/i.test(a.name || ""));
          const url = (exe && exe.browser_download_url) || rel.html_url;
          const tag = rel.tag_name || "";
          if (!url) return;
          releaseLinks.forEach((el) => {
            el.setAttribute("href", url);
            const mode = el.getAttribute("data-release-label");
            if (tag && mode === "hero") el.textContent = `↓ Download ${tag}`;
            else if (tag && mode === "guide") el.textContent = `↓ Download EYE68-Setup-x64.exe (${tag})`;
            else if (tag && mode === "nav") el.textContent = `↓ ${tag}`;
          });
        })
        .catch(() => {
          /* Keep safe fallback href pointing to https://github.com/PRN-6/EYE/releases */
        });
    }
  });
})();
