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
   * Pure HTML5 Canvas interactive 3D wireframe renderer (Module 03 / Module 08).
   */
  render3DAsset(canvas, preset = "polyhedron") {
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    let angleX = 0.4;
    let angleY = 0.6;
    let dragging = false;
    let lastX = 0;
    let lastY = 0;

    canvas.addEventListener("pointerdown", (e) => {
      dragging = true;
      lastX = e.clientX;
      lastY = e.clientY;
    });
    window.addEventListener("pointerup", () => { dragging = false; });
    canvas.addEventListener("pointermove", (e) => {
      if (!dragging) return;
      angleY += (e.clientX - lastX) * 0.012;
      angleX += (e.clientY - lastY) * 0.012;
      lastX = e.clientX;
      lastY = e.clientY;
    });

    function buildGeometry(kind) {
      const verts = [];
      const edges = [];
      if (kind === "cube") {
        for (const x of [-1, 1]) for (const y of [-1, 1]) for (const z of [-1, 1]) verts.push([x, y, z]);
        const pairs = [[0,1],[2,3],[4,5],[6,7],[0,2],[1,3],[4,6],[5,7],[0,4],[1,5],[2,6],[3,7]];
        edges.push(...pairs);
      } else if (kind === "torus") {
        const R = 1.05, r = 0.42, segU = 16, segV = 8;
        for (let i = 0; i < segU; i++) {
          const u = (i / segU) * Math.PI * 2;
          for (let j = 0; j < segV; j++) {
            const v = (j / segV) * Math.PI * 2;
            verts.push([(R + r * Math.cos(v)) * Math.cos(u), r * Math.sin(v), (R + r * Math.cos(v)) * Math.sin(u)]);
            const idx = i * segV + j;
            const nextU = ((i + 1) % segU) * segV + j;
            const nextV = i * segV + ((j + 1) % segV);
            edges.push([idx, nextU], [idx, nextV]);
          }
        }
      } else if (kind === "dna") {
        const steps = 16;
        for (let i = 0; i < steps; i++) {
          const t = (i / steps) * Math.PI * 3;
          const y = (i / (steps - 1) - 0.5) * 2.2;
          verts.push([Math.cos(t) * 0.8, y, Math.sin(t) * 0.8]);
          verts.push([Math.cos(t + Math.PI) * 0.8, y, Math.sin(t + Math.PI) * 0.8]);
          edges.push([2 * i, 2 * i + 1]);
          if (i > 0) edges.push([2 * (i - 1), 2 * i], [2 * (i - 1) + 1, 2 * i + 1]);
        }
      } else {
        // Octahedron / Polyhedron diamond
        const t = (1 + Math.sqrt(5)) / 2;
        const raw = [
          [-1, t, 0], [1, t, 0], [-1, -t, 0], [1, -t, 0],
          [0, -1, t], [0, 1, t], [0, -1, -t], [0, 1, -t],
          [t, 0, -1], [t, 0, 1], [-t, 0, -1], [-t, 0, 1],
        ];
        for (const v of raw) {
          const len = Math.hypot(v[0], v[1], v[2]);
          verts.push([v[0] / len * 1.3, v[1] / len * 1.3, v[2] / len * 1.3]);
        }
        for (let i = 0; i < verts.length; i++) {
          for (let j = i + 1; j < verts.length; j++) {
            const d = Math.hypot(verts[i][0] - verts[j][0], verts[i][1] - verts[j][1], verts[i][2] - verts[j][2]);
            if (d < 1.45) edges.push([i, j]);
          }
        }
      }
      return { verts, edges };
    }

    const { verts, edges } = buildGeometry(preset);

    function drawFrame() {
      const w = canvas.width;
      const h = canvas.height;
      ctx.clearRect(0, 0, w, h);
      if (!dragging) {
        angleY += 0.012;
        angleX += 0.004;
      }
      const cosX = Math.cos(angleX), sinX = Math.sin(angleX);
      const cosY = Math.cos(angleY), sinY = Math.sin(angleY);

      const projected = verts.map(([x, y, z]) => {
        const x1 = x * cosY - z * sinY;
        const z1 = x * sinY + z * cosY;
        const y2 = y * cosX - z1 * sinX;
        const z2 = y * sinX + z1 * cosX;
        const scale = 2.8 / (3.8 - z2);
        return [w / 2 + x1 * scale * (Math.min(w, h) * 0.28), h / 2 + y2 * scale * (Math.min(w, h) * 0.28), z2];
      });

      ctx.lineWidth = 1.8;
      for (const [a, b] of edges) {
        const p1 = projected[a], p2 = projected[b];
        const alpha = Math.max(0.2, Math.min(0.95, 0.55 + (p1[2] + p2[2]) * 0.2));
        ctx.strokeStyle = `rgba(245, 158, 11, ${alpha.toFixed(2)})`;
        ctx.beginPath();
        ctx.moveTo(p1[0], p1[1]);
        ctx.lineTo(p2[0], p2[1]);
        ctx.stroke();
      }

      for (const [px, py] of projected) {
        ctx.fillStyle = "#34d399";
        ctx.beginPath();
        ctx.arc(px, py, 3, 0, Math.PI * 2);
        ctx.fill();
      }

      requestAnimationFrame(drawFrame);
    }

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
