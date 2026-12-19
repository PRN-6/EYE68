/* EYE68 — Tactile Optical Drafting Scripts
   Purposeful interactions only:
   - Damped ASCII optical aperture (iris tracks cursor, real yaw/pitch readout, blink on click)
   - Restrained drafting-glyph cursor trail (no rainbow confetti, toggleable)
   - True 220 ms dwell + 420 ms cubic smoothstep 4x4 grid simulator matching main.py & virtual_cursor.py
   - Copy-to-clipboard buttons & scroll reveals */

(function () {
  "use strict";

  const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const isTouch = window.matchMedia && window.matchMedia("(pointer: coarse)").matches;

  const store = {
    get(k, fb) {
      try {
        const v = localStorage.getItem(k);
        return v === null ? fb : v === "1";
      } catch (_e) {
        return fb;
      }
    },
    set(k, v) {
      try {
        localStorage.setItem(k, v ? "1" : "0");
      } catch (_e) {
        /* ignore */
      }
    },
  };

  let trackFx = store.get("eye68_track_fx", !reduced);

  function syncTrackBtn() {
    document.querySelectorAll("[data-toggle-fx]").forEach((btn) => {
      btn.textContent = trackFx ? "RETICLE: ON" : "RETICLE: OFF";
      btn.classList.toggle("on", trackFx);
    });
    const ring = document.getElementById("reticle-ring");
    if (ring && (!trackFx || isTouch)) ring.style.opacity = "0";
  }

  document.addEventListener("DOMContentLoaded", () => {
    // Inject drafting canvas + optical reticle once.
    const canvas = document.createElement("canvas");
    canvas.id = "draft-canvas";
    document.body.appendChild(canvas);

    const ring = document.createElement("div");
    ring.id = "reticle-ring";
    document.body.appendChild(ring);

    const ctx = canvas.getContext("2d");
    let vw = window.innerWidth;
    let vh = window.innerHeight;
    function resize() {
      vw = window.innerWidth;
      vh = window.innerHeight;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.floor(vw * dpr);
      canvas.height = Math.floor(vh * dpr);
      canvas.style.width = vw + "px";
      canvas.style.height = vh + "px";
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    resize();
    window.addEventListener("resize", resize);

    document.querySelectorAll("[data-toggle-fx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        trackFx = !trackFx;
        store.set("eye68_track_fx", trackFx);
        syncTrackBtn();
      });
    });
    syncTrackBtn();

    // Restrained Swiss drafting plotter trail (monochrome stone + occasional #D4FF00 tick)
    const MARKS = ["+", "·", "│", "─", "×", "0", "1"];
    const marks = [];
    let mx = vw * 0.5;
    let my = vh * 0.35;
    let rx = mx;
    let ry = my;
    let lastX = mx;
    let lastY = my;
    let cursorSeen = false;
    let tickCount = 0;

    function dropMark(x, y, forceAccent) {
      if (!trackFx || reduced) return;
      const accent = forceAccent || tickCount % 9 === 0;
      const ch = forceAccent ? "⊕" : MARKS[tickCount % MARKS.length];
      marks.push({
        x,
        y,
        ch,
        accent,
        life: 1.0,
        decay: forceAccent ? 0.026 : 0.022,
      });
      if (marks.length > 42) marks.shift();
      tickCount++;
    }

    const navCoord = document.getElementById("nav-coord");
    const eyeYaw = document.getElementById("eye-yaw");
    const eyePitch = document.getElementById("eye-pitch");
    const eyeState = document.getElementById("eye-state");

    window.addEventListener("pointermove", (e) => {
      mx = e.clientX;
      my = e.clientY;
      cursorSeen = true;
      if (trackFx && !isTouch) ring.style.opacity = "0.95";
      if (Math.hypot(mx - lastX, my - lastY) >= 44) {
        dropMark(mx, my, false);
        lastX = mx;
        lastY = my;
      }
      if (navCoord) {
        const px = String(Math.round(mx)).padStart(4, "0");
        const py = String(Math.round(my)).padStart(4, "0");
        navCoord.textContent = `${px} · ${py}`;
      }
    });

    window.addEventListener("pointerdown", (e) => {
      ring.classList.add("is-pressed");
      dropMark(e.clientX, e.clientY, true);
      if (eyeState) eyeState.textContent = "PULSE";
      setTimeout(() => {
        ring.classList.remove("is-pressed");
        if (eyeState) eyeState.textContent = "LOCK";
      }, 150);
    });

    window.addEventListener("pointerleave", () => {
      ring.style.opacity = "0";
    });

    // Optical ASCII Aperture (damped iris tracking + authentic blink)
    const eyeEl = document.getElementById("ascii-eye");
    let smoothNx = 0;
    let smoothNy = 0;
    let blinking = false;

    function buildEyeText(nx, ny, closed) {
      const W = 37;
      const H = 11;
      const cy = (H - 1) / 2;
      const cx = (W - 1) / 2;
      if (closed) {
        const out = [];
        for (let y = 0; y < H; y++) {
          let row = "";
          for (let x = 0; x < W; x++) {
            const tx = (x - cx) / cx;
            if (Math.abs(y - cy) < 0.1 && Math.abs(tx) <= 0.94) row += '<span class="lid">-</span>';
            else if (Math.abs(y - (cy - 1)) < 0.1 && Math.abs(tx) <= 0.56) row += ".";
            else if (Math.abs(y - (cy + 1)) < 0.1 && Math.abs(tx) <= 0.36) row += ".";
            else if (x === Math.round(cx) && (y === 0 || y === H - 1)) row += "|";
            else row += " ";
          }
          out.push(row);
        }
        return out.join("\n");
      }

      const ix = cx + nx * 7.2;
      const iy = cy + ny * 1.65;
      const rows = [];
      for (let y = 0; y < H; y++) {
        let row = "";
        for (let x = 0; x < W; x++) {
          const tx = (x - cx) / cx;
          const ty = (y - cy) / (cy - 0.3);
          const lid = 1.0 - tx * tx * 0.92;
          // Subtle outer optical crosshair ticks
          if ((y === 0 || y === H - 1) && x === Math.round(cx)) {
            row += "|";
            continue;
          }
          if (Math.abs(ty) > lid * 1.05) {
            row += " ";
          } else if (Math.abs(Math.abs(ty) - lid) < 0.24 && Math.abs(tx) < 0.96) {
            row += `<span class="lid">${Math.abs(tx) > 0.78 ? (ty * tx > 0 ? "\\" : "/") : "-"}</span>`;
          } else {
            const dx = (x - ix) / 1.95;
            const dy = y - iy;
            const d = Math.hypot(dx, dy);
            if (d < 0.55) row += '<span class="iris">@</span>';
            else if (d < 1.25) row += '<span class="iris">O</span>';
            else if (d < 2.05) row += '<span class="iris">*</span>';
            else if (d < 2.85) row += ":";
            else if (Math.abs(x - Math.round(ix)) === 0 && Math.abs(y - Math.round(iy)) < 4) row += ".";
            else if (Math.abs(y - Math.round(iy)) === 0) row += ".";
            else row += " ";
          }
        }
        rows.push(row);
      }
      return rows.join("\n");
    }

    function triggerBlink(ms) {
      if (!eyeEl || blinking) return;
      blinking = true;
      eyeEl.innerHTML = buildEyeText(smoothNx, smoothNy, true);
      if (eyeState) eyeState.textContent = "BLINK";
      setTimeout(() => {
        blinking = false;
        if (eyeState) eyeState.textContent = "LOCK";
      }, ms);
    }

    if (eyeEl) {
      eyeEl.innerHTML = buildEyeText(0, 0, false);
      eyeEl.closest(".aperture")?.addEventListener("click", () => triggerBlink(190));
      setInterval(() => {
        if (!reduced && Math.random() < 0.72) triggerBlink(145);
      }, 4600);
    }

    function frame() {
      ctx.clearRect(0, 0, vw, vh);
      if (trackFx && cursorSeen && !isTouch) {
        rx += (mx - rx) * 0.28;
        ry += (my - ry) * 0.28;
        ring.style.transform = `translate3d(${rx.toFixed(1)}px, ${ry.toFixed(1)}px, 0)`;
      }

      if (trackFx && marks.length) {
        ctx.font = "400 11px 'IBM Plex Mono', monospace";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        for (let i = marks.length - 1; i >= 0; i--) {
          const m = marks[i];
          m.life -= m.decay;
          if (m.life <= 0) {
            marks.splice(i, 1);
            continue;
          }
          ctx.globalAlpha = m.life * (m.accent ? 0.72 : 0.28);
          ctx.fillStyle = m.accent ? "#D4FF00" : "#ECEAE2";
          ctx.fillText(m.ch, m.x, m.y);
        }
        ctx.globalAlpha = 1;
      }

      if (eyeEl && !blinking) {
        const rect = eyeEl.getBoundingClientRect();
        const cx = rect.left + rect.width * 0.5;
        const cy = rect.top + rect.height * 0.5;
        const targetNx = Math.max(-1, Math.min(1, (mx - cx) / 420));
        const targetNy = Math.max(-1, Math.min(1, (my - cy) / 300));
        smoothNx += (targetNx - smoothNx) * 0.14;
        smoothNy += (targetNy - smoothNy) * 0.14;
        eyeEl.innerHTML = buildEyeText(smoothNx, smoothNy, false);
        if (eyeYaw) eyeYaw.textContent = `${smoothNx >= 0 ? "+" : ""}${(smoothNx * 16.5).toFixed(1)}°`;
        if (eyePitch) eyePitch.textContent = `${smoothNy >= 0 ? "+" : ""}${(smoothNy * 11.0).toFixed(1)}°`;
      }

      requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);

    // Copy buttons (works on both .cmd-strip and .code-block)
    document.querySelectorAll(".cmd-strip .copy-inline, .code-block .copy-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const host = btn.closest(".cmd-strip, .code-block");
        const pre = host?.querySelector("pre");
        if (!pre || !navigator.clipboard) return;
        const txt = pre.innerText.replace(/^\$\s*/gm, "").trim();
        navigator.clipboard.writeText(txt).then(() => {
          const prev = btn.textContent;
          btn.textContent = "COPIED";
          setTimeout(() => (btn.textContent = prev), 1100);
        });
      });
    });

    // Inject copy buttons on bare .code-block containers lacking one
    document.querySelectorAll(".code-block").forEach((block) => {
      if (block.querySelector(".copy-btn")) return;
      const pre = block.querySelector("pre");
      if (!pre) return;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "copy-btn";
      btn.textContent = "COPY";
      btn.addEventListener("click", () => {
        if (!navigator.clipboard) return;
        navigator.clipboard.writeText(pre.innerText.trim()).then(() => {
          btn.textContent = "COPIED";
          setTimeout(() => (btn.textContent = "COPY"), 1100);
        });
      });
      block.appendChild(btn);
    });

    // Scroll reveal (strictly opt-in for below-the-fold only, never dims visible content!)
    const barEls = document.querySelectorAll(".bar-fill");
    const revealEls = document.querySelectorAll(".reveal");
    if ("IntersectionObserver" in window && !reduced) {
      revealEls.forEach((el) => {
        const rect = el.getBoundingClientRect();
        if (rect.top > window.innerHeight * 0.98) {
          el.classList.add("will-animate");
        } else {
          el.classList.add("in-view");
        }
      });
      const io = new IntersectionObserver(
        (entries) => {
          entries.forEach((en) => {
            if (!en.isIntersecting) return;
            en.target.classList.add("in-view");
            if (en.target.classList.contains("bar-fill")) {
              en.target.style.width = en.target.getAttribute("data-fill") || "0%";
            }
            io.unobserve(en.target);
          });
        },
        { threshold: 0.04 }
      );
      revealEls.forEach((el) => io.observe(el));
      barEls.forEach((b) => io.observe(b));
    } else {
      barEls.forEach((b) => {
        b.style.width = b.getAttribute("data-fill") || "0%";
      });
    }

    // Authentic 4x4 Invisible Grid Optical Test Bench (real 220ms dwell + 420ms smoothstep!)
    const sim = document.getElementById("grid-sim");
    if (sim) {
      const itemsByCell = [
        ["File", "Edit"], ["View", "Run"], ["Docs", "Diff"], ["Min", "Close"],
        ["Tree", "Open"], ["Find", "Test"], ["Tab 1", "Tab 2"], ["Side", "Gear"],
        ["Iris", "Pose"], ["1€", "Lock"], ["Log", "JSON"], ["Pin", "Note"],
        ["Tray", "Keys"], ["Build", "CI"], ["Help", "Info"], ["Exit", "Save"],
      ];
      const cells = [];
      for (let i = 0; i < 16; i++) {
        const r = Math.floor(i / 4) + 1;
        const c = (i % 4) + 1;
        const el = document.createElement("div");
        el.className = "sim-cell";
        const tag = document.createElement("span");
        tag.className = "sim-cell-tag";
        tag.textContent = `R${r}C${c}`;
        el.appendChild(tag);
        itemsByCell[i].forEach((name, idx) => {
          const it = document.createElement("span");
          it.className = "sim-item";
          it.innerHTML = `<span class="num">${idx + 1}</span>${name}`;
          el.appendChild(it);
        });
        sim.appendChild(el);
        cells.push(el);
      }

      const simCircle = document.createElement("div");
      simCircle.className = "sim-circle";
      sim.appendChild(simCircle);

      const simVC = document.createElement("div");
      simVC.className = "sim-vcursor";
      sim.appendChild(simVC);

      const outCell = document.getElementById("sim-active-cell");
      const outSel = document.getElementById("sim-selected-item");
      const dwellBar = document.getElementById("dwell-fill");
      const btnGrid = document.getElementById("sim-toggle-grid");
      const btnCircle = document.getElementById("sim-toggle-circle");
      const btnPinch = document.getElementById("sim-pinch-btn");

      const DWELL_MS = 220;
      const GLIDE_MS = 420;
      let showGrid = false;
      let showCircle = false;
      let activeIdx = 5;
      let pendingIdx = null;
      let pendingSince = 0;
      let selIdx = -1;

      let glideFrom = { x: 0, y: 0 };
      let glideTo = { x: 0, y: 0 };
      let curPos = { x: 0, y: 0 };
      let glideStart = 0;
      let gliding = false;

      sim.classList.add("grid-hidden", "circle-hidden");

      function syncBtns() {
        if (btnGrid) {
          btnGrid.textContent = showGrid ? "GRID: SHOWN" : "GRID: HIDDEN";
          btnGrid.classList.toggle("on", showGrid);
        }
        if (btnCircle) {
          btnCircle.textContent = showCircle ? "CIRCLE: SHOWN" : "CIRCLE: HIDDEN";
          btnCircle.classList.toggle("on", showCircle);
        }
      }

      function startGlide(tx, ty, now) {
        glideFrom = { x: curPos.x, y: curPos.y };
        glideTo = { x: tx, y: ty };
        glideStart = now;
        gliding = true;
      }

      function commitCell(idx, instant) {
        cells.forEach((el, k) => {
          el.classList.toggle("active", k === idx);
          el.querySelectorAll(".sim-item").forEach((it) => it.classList.remove("selected"));
        });
        activeIdx = idx;
        selIdx = -1;
        const r = Math.floor(idx / 4) + 1;
        const c = (idx % 4) + 1;
        if (outCell) outCell.textContent = `R${r}C${c}`;
        if (outSel) outSel.textContent = "—";
        const cr = cells[idx].getBoundingClientRect();
        const sr = sim.getBoundingClientRect();
        const tx = cr.left - sr.left + cr.width * 0.5;
        const ty = cr.top - sr.top + cr.height * 0.5;
        if (instant) {
          curPos = { x: tx, y: ty };
          glideTo = { x: tx, y: ty };
          gliding = false;
        } else {
          startGlide(tx, ty, performance.now());
        }
      }

      function pinchStep() {
        const items = cells[activeIdx].querySelectorAll(".sim-item");
        if (!items.length) return;
        selIdx = (selIdx + 1) % items.length;
        items.forEach((it, j) => it.classList.toggle("selected", j === selIdx));
        const ir = items[selIdx].getBoundingClientRect();
        const sr = sim.getBoundingClientRect();
        startGlide(ir.left - sr.left + ir.width * 0.5, ir.top - sr.top + ir.height * 0.5, performance.now());
        if (outSel) outSel.textContent = `[${selIdx + 1}] ${itemsByCell[activeIdx][selIdx]}`;
      }

      btnGrid?.addEventListener("click", () => {
        showGrid = !showGrid;
        sim.classList.toggle("grid-hidden", !showGrid);
        syncBtns();
      });
      btnCircle?.addEventListener("click", () => {
        showCircle = !showCircle;
        sim.classList.toggle("circle-hidden", !showCircle);
        syncBtns();
      });
      btnPinch?.addEventListener("click", pinchStep);
      sim.addEventListener("click", pinchStep);

      let hoverIdx = activeIdx;
      sim.addEventListener("pointermove", (e) => {
        const sr = sim.getBoundingClientRect();
        const lx = e.clientX - sr.left;
        const ly = e.clientY - sr.top;
        simCircle.style.left = lx + "px";
        simCircle.style.top = ly + "px";
        simCircle.style.opacity = "1";
        const col = Math.min(3, Math.max(0, Math.floor((lx / Math.max(sr.width, 1)) * 4)));
        const row = Math.min(3, Math.max(0, Math.floor((ly / Math.max(sr.height, 1)) * 4)));
        hoverIdx = row * 4 + col;
        if (hoverIdx === activeIdx) {
          pendingIdx = null;
          if (dwellBar) dwellBar.style.width = "0%";
        } else if (pendingIdx !== hoverIdx) {
          pendingIdx = hoverIdx;
          pendingSince = performance.now();
        }
      });

      sim.addEventListener("pointerleave", () => {
        simCircle.style.opacity = "0";
        pendingIdx = null;
        if (dwellBar) dwellBar.style.width = "0%";
      });

      setTimeout(() => commitCell(5, true), 40);
      function simTick(now) {
        if (pendingIdx !== null) {
          const elapsed = now - pendingSince;
          const pct = Math.min(100, (elapsed / DWELL_MS) * 100);
          if (dwellBar) dwellBar.style.width = pct.toFixed(0) + "%";
          if (elapsed >= DWELL_MS) {
            const next = pendingIdx;
            pendingIdx = null;
            if (dwellBar) dwellBar.style.width = "0%";
            commitCell(next, false);
          }
        }
        if (gliding) {
          const t = Math.min(1, Math.max(0, (now - glideStart) / GLIDE_MS));
          const eased = t * t * (3 - 2 * t); // exact smoothstep from virtual_cursor.py
          curPos.x = glideFrom.x + (glideTo.x - glideFrom.x) * eased;
          curPos.y = glideFrom.y + (glideTo.y - glideFrom.y) * eased;
          if (t >= 1) gliding = false;
        }
        simVC.style.left = curPos.x.toFixed(1) + "px";
        simVC.style.top = curPos.y.toFixed(1) + "px";
        requestAnimationFrame(simTick);
      }
      requestAnimationFrame(simTick);
      syncBtns();
    }
  });
})();
