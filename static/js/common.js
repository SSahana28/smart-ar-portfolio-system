/**
 * Shared client utilities + pure-Canvas 3D asset renderer for Smart AR Portfolio System.
 */

window.ARCardApp = {
  toast(message, isError = false) {
    const el = document.getElementById("toast");
    if (!el) return;
    el.textContent = message;
    el.style.borderColor = isError ? "var(--danger)" : "var(--accent)";
    el.classList.add("show");
    clearTimeout(window.__toastTimer);
    window.__toastTimer = setTimeout(() => el.classList.remove("show"), 3200);
  },

  async api(url, options = {}) {
    const config = {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    };
    if (options.body instanceof FormData) {
      delete config.headers["Content-Type"];
    }
    const res = await fetch(url, config);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error(data.error || `Request failed (${res.status})`);
      err.status = res.status;
      if (typeof data.retry_after === "number") err.retryAfter = data.retry_after;
      throw err;
    }
    return data;
  },

  cacheCard(card) {
    if (!card || !card.card_id) return;
    try {
      const cache = JSON.parse(localStorage.getItem("smart_ar_cache") || "{}");
      cache[card.card_id.toUpperCase()] = card;
      localStorage.setItem("smart_ar_cache", JSON.stringify(cache));
    } catch {
      // Ignore storage errors
    }
  },

  getCachedCard(cardId) {
    try {
      const cache = JSON.parse(localStorage.getItem("smart_ar_cache") || "{}");
      return cache[String(cardId).toUpperCase()] || null;
    } catch {
      return null;
    }
  },

  recordEvent(cardId, eventType, source = "direct") {
    if (!cardId) return;
    fetch(`/api/cards/${encodeURIComponent(cardId)}/events`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ event_type: eventType, source }),
      keepalive: true,
    }).catch(() => {});
  },

  attachTilt(element) {
    if (!element) return;
    element.addEventListener("mousemove", (e) => {
      const rect = element.getBoundingClientRect();
      const x = (e.clientX - rect.left) / rect.width;
      const y = (e.clientY - rect.top) / rect.height;
      const rotY = (x - 0.5) * 12;
      const rotX = (0.5 - y) * 10;
      element.style.transform = `rotateX(${rotX}deg) rotateY(${rotY}deg)`;
    });
    element.addEventListener("mouseleave", () => {
      element.style.transform = "rotateX(0deg) rotateY(0deg)";
    });
  },

  escapeHtml(str) {
    return String(str || "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  },

  async copyText(text, successMsg) {
    const val = String(text || "").trim();
    if (!val) return false;
    try {
      await navigator.clipboard.writeText(val);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = val;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
    }
    this.toast(successMsg || `Copied: ${val}`);
    return true;
  },

  gmailComposeUrl(email, name = "") {
    const to = encodeURIComponent(String(email || "").trim());
    const su = encodeURIComponent(name ? `Hello ${name} — via Smart AR Card` : "Hello — via Smart AR Card");
    return `https://mail.google.com/mail/?view=cm&fs=1&to=${to}&su=${su}`;
  },

  initials(name) {
    const parts = String(name || "AR").trim().split(/\s+/);
    return parts.slice(0, 2).map((p) => p[0]?.toUpperCase() || "").join("") || "AR";
  },

  downloadVCard(card, source = "direct") {
    if (!card) return;
    const esc = (v) => String(v || "").replace(/\\/g, "\\\\").replace(/;/g, "\\;").replace(/,/g, "\\,").replace(/\n/g, "\\n");
    const lines = [
      "BEGIN:VCARD",
      "VERSION:3.0",
      `FN:${esc(card.name)}`,
      card.company ? `ORG:${esc(card.company)}` : "",
      card.designation ? `TITLE:${esc(card.designation)}` : "",
      card.phone ? `TEL;TYPE=CELL:${esc(card.phone)}` : "",
      card.email ? `EMAIL;TYPE=INTERNET:${esc(card.email)}` : "",
      card.website ? `URL:${esc(card.website)}` : "",
      card.location ? `ADR;TYPE=WORK:;;${esc(card.location)};;;;` : "",
      "END:VCARD",
    ].filter(Boolean);
    const blob = new Blob([lines.join("\r\n") + "\r\n"], { type: "text/vcard;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${String(card.name || card.card_id || "contact").replace(/[^A-Za-z0-9_-]+/g, "_")}.vcf`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    this.recordEvent(card.card_id, "click_vcard", source);
    this.toast("Contact card (.vcf) saved");
  },

  /**
   * Real-time shaded 3D Wavefront .obj/.mtl renderer loading Blender 5.3 assets (Module 03 / Module 08).
   */
  __objMeshCache: {},

  async loadBlenderAsset(preset = "polyhedron") {
    const allowed = new Set(["polyhedron", "torus", "cube", "dna"]);
    const key = allowed.has(String(preset || "").toLowerCase())
      ? String(preset).toLowerCase()
      : "polyhedron";
    if (this.__objMeshCache[key]) return this.__objMeshCache[key];

    const fallbackColor = key === "torus" || key === "dna" ? [52, 211, 153] : [245, 158, 11];
    const [objText, mtlText] = await Promise.all([
      fetch(`/static/models/${key}.obj`).then((r) => (r.ok ? r.text() : "")),
      fetch(`/static/models/${key}.mtl`).then((r) => (r.ok ? r.text() : "")).catch(() => ""),
    ]);

    let baseColor = fallbackColor;
    const kdMatch = mtlText.match(/Kd\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)/);
    if (kdMatch) {
      baseColor = [
        Math.round(parseFloat(kdMatch[1]) * 255),
        Math.round(parseFloat(kdMatch[2]) * 255),
        Math.round(parseFloat(kdMatch[3]) * 255),
      ];
    }

    const rawVerts = [];
    const tris = [];
    for (const rawLine of objText.split(/\r?\n/)) {
      const line = rawLine.trim();
      if (!line || line.startsWith("#")) continue;
      if (line.startsWith("v ")) {
        const parts = line.split(/\s+/);
        if (parts.length >= 4) {
          rawVerts.push([parseFloat(parts[1]), parseFloat(parts[2]), parseFloat(parts[3])]);
        }
      } else if (line.startsWith("f ")) {
        const tokens = line.split(/\s+/).slice(1);
        const idx = tokens
          .map((tok) => parseInt(tok.split("/")[0], 10))
          .filter((n) => !Number.isNaN(n))
          .map((n) => (n < 0 ? rawVerts.length + n : n - 1));
        for (let i = 1; i + 1 < idx.length; i++) {
          tris.push([idx[0], idx[i], idx[i + 1]]);
        }
      }
    }

    // Center at origin and normalize radius to 1.0
    let cx = 0, cy = 0, cz = 0;
    for (const v of rawVerts) { cx += v[0]; cy += v[1]; cz += v[2]; }
    const count = Math.max(1, rawVerts.length);
    cx /= count; cy /= count; cz /= count;

    let maxR = 0.001;
    const centered = rawVerts.map(([x, y, z]) => {
      const dx = x - cx, dy = y - cy, dz = z - cz;
      const r = Math.hypot(dx, dy, dz);
      if (r > maxR) maxR = r;
      return [dx, dy, dz];
    });
    const verts = centered.map(([x, y, z]) => [x / maxR, y / maxR, z / maxR]);

    const mesh = { key, verts, tris, baseColor };
    this.__objMeshCache[key] = mesh;
    return mesh;
  },

  render3DAsset(canvas, preset = "polyhedron") {
    if (!canvas) return;
    if (canvas.__arRaf) {
      cancelAnimationFrame(canvas.__arRaf);
      canvas.__arRaf = null;
    }

    const ctx = canvas.getContext("2d");
    const state = canvas.__arState || { angleX: 0.35, angleY: 0.65, dragging: false, lastX: 0, lastY: 0 };
    canvas.__arState = state;

    if (!canvas.dataset.arBound) {
      canvas.dataset.arBound = "1";
      canvas.addEventListener("pointerdown", (e) => {
        state.dragging = true;
        state.lastX = e.clientX;
        state.lastY = e.clientY;
        canvas.style.cursor = "grabbing";
      });
      window.addEventListener("pointerup", () => {
        state.dragging = false;
        canvas.style.cursor = "grab";
      });
      canvas.addEventListener("pointermove", (e) => {
        if (!state.dragging) return;
        state.angleY += (e.clientX - state.lastX) * 0.012;
        state.angleX += (e.clientY - state.lastY) * 0.012;
        state.lastX = e.clientX;
        state.lastY = e.clientY;
      });
    }

    let activeMesh = null;
    let disposed = false;
    const token = Symbol("render");
    canvas.__arToken = token;

    this.loadBlenderAsset(preset)
      .then((mesh) => {
        if (!disposed && canvas.__arToken === token) activeMesh = mesh;
      })
      .catch(() => {});

    const drawFrame = () => {
      if (canvas.__arToken !== token) {
        disposed = true;
        return;
      }
      const w = canvas.width;
      const h = canvas.height;
      ctx.clearRect(0, 0, w, h);

      // Ambient studio backdrop glow
      const glow = ctx.createRadialGradient(w * 0.5, h * 0.48, 8, w * 0.5, h * 0.48, Math.min(w, h) * 0.55);
      glow.addColorStop(0, "rgba(168, 85, 247, 0.24)");
      glow.addColorStop(1, "rgba(6, 3, 20, 0.0)");
      ctx.fillStyle = glow;
      ctx.fillRect(0, 0, w, h);

      if (!state.dragging) {
        state.angleY += 0.012;
        state.angleX += 0.003;
      }

      if (!activeMesh || !activeMesh.tris.length) {
        ctx.fillStyle = "rgba(203, 213, 225, 0.8)";
        ctx.font = "600 12px system-ui, sans-serif";
        ctx.fillText("Loading Blender 3D mesh...", 14, h - 14);
        canvas.__arRaf = requestAnimationFrame(drawFrame);
        return;
      }

      const cosX = Math.cos(state.angleX), sinX = Math.sin(state.angleX);
      const cosY = Math.cos(state.angleY), sinY = Math.sin(state.angleY);
      const scaleFactor = Math.min(w, h) * 0.36;

      const rot = activeMesh.verts.map(([x, y, z]) => {
        const x1 = x * cosY - z * sinY;
        const z1 = x * sinY + z * cosY;
        const y2 = y * cosX - z1 * sinX;
        const z2 = y * sinX + z1 * cosX;
        const pScale = 2.8 / (3.4 - z2);
        return [w / 2 + x1 * pScale * scaleFactor, h / 2 - y2 * pScale * scaleFactor, x1, y2, z2];
      });

      const faces = [];
      for (const [a, b, c] of activeMesh.tris) {
        const p0 = rot[a], p1 = rot[b], p2 = rot[c];
        if (!p0 || !p1 || !p2) continue;

        // 3D surface normal for backface culling & directional lighting
        const ux = p1[2] - p0[2], uy = p1[3] - p0[3], uz = p1[4] - p0[4];
        const vx = p2[2] - p0[2], vy = p2[3] - p0[3], vz = p2[4] - p0[4];
        const nx = uy * vz - uz * vy;
        const ny = uz * vx - ux * vz;
        const nz = ux * vy - uy * vx;

        // Screen-space winding / forward normal cull
        if ((p1[0] - p0[0]) * (p2[1] - p0[1]) - (p1[1] - p0[1]) * (p2[0] - p0[0]) >= 0) continue;

        const nLen = Math.hypot(nx, ny, nz) || 1;
        const nnx = nx / nLen, nny = ny / nLen, nnz = Math.abs(nz) / nLen;
        const keyDot = Math.max(0, nnx * 0.42 + nny * 0.58 + nnz * 0.68);
        const rimDot = Math.max(0, -nnx * 0.65 + nny * 0.25 + nnz * 0.4);
        const spec = Math.pow(nnz, 14) * 0.45;
        const shade = 0.24 + keyDot * 0.72 + rimDot * 0.22;
        const zAvg = (p0[4] + p1[4] + p2[4]) / 3;
        faces.push({ p0, p1, p2, zAvg, shade, spec });
      }

      faces.sort((a, b) => a.zAvg - b.zAvg);

      const [br, bg, bb] = activeMesh.baseColor;
      ctx.lineWidth = 0.7;
      for (const f of faces) {
        const r = Math.min(255, Math.round(br * f.shade + 255 * f.spec));
        const g = Math.min(255, Math.round(bg * f.shade + 255 * f.spec));
        const b = Math.min(255, Math.round(bb * f.shade + 255 * f.spec));
        const fill = `rgb(${r},${g},${b})`;
        ctx.fillStyle = fill;
        ctx.strokeStyle = activeMesh.tris.length <= 120 ? "rgba(11, 7, 30, 0.35)" : fill;
        ctx.beginPath();
        ctx.moveTo(f.p0[0], f.p0[1]);
        ctx.lineTo(f.p1[0], f.p1[1]);
        ctx.lineTo(f.p2[0], f.p2[1]);
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
      }

      ctx.fillStyle = "rgba(226, 232, 240, 0.85)";
      ctx.font = "600 11px system-ui, sans-serif";
      ctx.fillText(`Blender 5.3 Mesh • ${activeMesh.key}.obj (${activeMesh.tris.length} tris)`, 12, h - 10);

      canvas.__arRaf = requestAnimationFrame(drawFrame);
    };

    drawFrame();
  },
  attachPasswordToggles(root = document) {
    root.querySelectorAll('input[type="password"]').forEach((input) => {
      if (input.dataset.pwEnhanced === "1" || input.dataset.noToggle === "1") return;
      input.dataset.pwEnhanced = "1";

      const wrap = document.createElement("div");
      wrap.className = "pw-wrap";
      input.parentNode.insertBefore(wrap, input);
      wrap.appendChild(input);

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "pw-toggle-btn";
      btn.textContent = "Show";
      btn.setAttribute("aria-label", "Show password");
      btn.setAttribute("aria-pressed", "false");
      btn.addEventListener("click", () => {
        const show = input.type === "password";
        input.type = show ? "text" : "password";
        btn.textContent = show ? "Hide" : "Show";
        btn.setAttribute("aria-label", show ? "Hide password" : "Show password");
        btn.setAttribute("aria-pressed", String(show));
      });
      wrap.appendChild(btn);
    });
  },

  showFormStatus(container, message, isError = true) {
    if (!container) return;
    if (container.__lockTimer) {
      clearInterval(container.__lockTimer);
      container.__lockTimer = null;
    }
    if (!message) {
      container.classList.add("hidden");
      container.textContent = "";
      return;
    }
    container.textContent = message;
    container.classList.toggle("ok", !isError);
    container.classList.remove("hidden");
  },

  startLoginLockCountdown(container, formEl, seconds) {
    if (!container) return;
    if (container.__lockTimer) {
      clearInterval(container.__lockTimer);
      container.__lockTimer = null;
    }
    const endTs = Date.now() + Math.max(1, Math.floor(seconds)) * 1000;
    const renderTick = () => {
      const rem = Math.max(0, Math.ceil((endTs - Date.now()) / 1000));
      if (rem <= 0) {
        clearInterval(container.__lockTimer);
        container.__lockTimer = null;
        this.showFormStatus(container, "2-minute cooldown complete. You can try signing in again.", false);
        return;
      }
      container.textContent = `Too many wrong sign-in attempts. Try after 2 min (${rem}s remaining).`;
      container.classList.remove("ok", "hidden");
    };
    renderTick();
    container.__lockTimer = setInterval(renderTick, 1000);

    const emailEl = formEl?.querySelector('input[type="email"]');
    if (emailEl && !emailEl.dataset.lockResetBound) {
      emailEl.dataset.lockResetBound = "1";
      emailEl.addEventListener("input", () => {
        if (container.__lockTimer) {
          clearInterval(container.__lockTimer);
          container.__lockTimer = null;
        }
      });
    }
  },

  handleLoginError(container, formEl, err) {
    if (err && typeof err.retryAfter === "number" && err.retryAfter > 0) {
      this.startLoginLockCountdown(container, formEl, err.retryAfter);
    } else {
      this.showFormStatus(container, err?.message || "Sign-in failed.", true);
    }
    this.toast(err?.message || "Sign-in failed.", true);
  },

  initForgotPasswordModal() {
    const modal = document.getElementById("forgot-pw-modal");
    if (!modal) return;
    const reqForm = document.getElementById("fp-request-form");
    const resetForm = document.getElementById("fp-reset-form");
    const statusBox = document.getElementById("fp-status");
    const fpEmail = document.getElementById("fp-email");
    const fpResetEmail = document.getElementById("fp-reset-email");

    const openModal = () => {
      const prefill =
        document.getElementById("ent-login-email")?.value ||
        document.getElementById("acct-login-email")?.value ||
        document.getElementById("login-email")?.value ||
        "";
      if (prefill && !fpEmail.value) fpEmail.value = prefill;
      this.showFormStatus(statusBox, "");
      reqForm.classList.remove("hidden");
      resetForm.classList.add("hidden");
      modal.classList.remove("hidden");
    };

    document.querySelectorAll(".forgot-pw-trigger").forEach((btn) => {
      btn.addEventListener("click", openModal);
    });
    document.getElementById("fp-close-btn")?.addEventListener("click", () => {
      modal.classList.add("hidden");
    });
    modal.addEventListener("click", (e) => {
      if (e.target === modal) modal.classList.add("hidden");
    });
    document.getElementById("fp-have-otp-btn")?.addEventListener("click", () => {
      if (fpEmail.value) fpResetEmail.value = fpEmail.value;
      reqForm.classList.add("hidden");
      resetForm.classList.remove("hidden");
      this.showFormStatus(statusBox, "");
    });
    document.getElementById("fp-back-btn")?.addEventListener("click", () => {
      resetForm.classList.add("hidden");
      reqForm.classList.remove("hidden");
      this.showFormStatus(statusBox, "");
    });

    reqForm?.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await this.api("/api/auth/forgot-password", {
          method: "POST",
          body: JSON.stringify({ email: fpEmail.value }),
        });
        fpResetEmail.value = fpEmail.value.trim();
        reqForm.classList.add("hidden");
        resetForm.classList.remove("hidden");
        this.showFormStatus(statusBox, res.message, false);
        this.toast("Verification OTP sent");
      } catch (err) {
        this.showFormStatus(statusBox, err.message, true);
        this.toast(err.message, true);
      }
    });

    resetForm?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const pw = document.getElementById("fp-new-pw").value;
      const confirmPw = document.getElementById("fp-confirm-pw").value;
      if (pw !== confirmPw) {
        this.showFormStatus(statusBox, "Passwords do not match.", true);
        return;
      }
      try {
        const res = await this.api("/api/auth/reset-password", {
          method: "POST",
          body: JSON.stringify({
            email: fpResetEmail.value,
            otp: document.getElementById("fp-otp").value,
            password: pw,
          }),
        });
        this.showFormStatus(statusBox, res.message, false);
        this.toast("Password updated successfully");
        resetForm.reset();
        setTimeout(() => modal.classList.add("hidden"), 1500);
      } catch (err) {
        this.showFormStatus(statusBox, err.message, true);
        this.toast(err.message, true);
      }
    });
  },

  initPWA() {
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }

    const installBtn = document.getElementById("install-app-btn");
    if (!installBtn) return;

    const isStandalone =
      window.matchMedia?.("(display-mode: standalone)")?.matches ||
      window.navigator.standalone === true;
    if (isStandalone) return;

    let deferredPrompt = null;
    window.addEventListener("beforeinstallprompt", (e) => {
      e.preventDefault();
      deferredPrompt = e;
      installBtn.classList.remove("hidden");
    });

    const isIOS = /iPad|iPhone|iPod/.test(navigator.userAgent) && !window.MSStream;
    if (isIOS) {
      installBtn.classList.remove("hidden");
    }

    installBtn.addEventListener("click", async () => {
      if (deferredPrompt) {
        deferredPrompt.prompt();
        const choice = await deferredPrompt.userChoice.catch(() => null);
        deferredPrompt = null;
        if (choice && choice.outcome === "accepted") {
          installBtn.classList.add("hidden");
          this.toast("Installing Smart AR Portfolio app...");
        }
        return;
      }
      if (isIOS) {
        this.toast("On iPhone/iPad: tap Share (↑) then Add to Home Screen.");
      }
    });

    window.addEventListener("appinstalled", () => {
      deferredPrompt = null;
      installBtn.classList.add("hidden");
      this.toast("Smart AR Portfolio installed as an app!");
    });
  },
};

document.addEventListener("DOMContentLoaded", () => {
  window.ARCardApp.attachPasswordToggles();
  window.ARCardApp.initForgotPasswordModal();
  window.ARCardApp.initPWA();

  const navLogout = document.getElementById("nav-logout-btn");
  if (navLogout) {
    navLogout.addEventListener("click", async () => {
      await fetch("/api/auth/logout", { method: "POST" }).catch(() => {});
      window.location.href = "/";
    });
  }
});
