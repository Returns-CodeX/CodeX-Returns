// app.js — Complete frontend with all fixes
const bgCanvas = (function initBg() {
  const canvas = document.getElementById("bg-canvas");
  if (!canvas) return { setMode: () => {}, setDensity: () => {}, pulse: () => {} };
  const ctx = canvas.getContext("2d");
  let w = 0, h = 0, mode = "repel", targetCount = 115, pulseBoost = 0;
  const pointer = { x: -9999, y: -9999, vx: 0, vy: 0, active: false };
  const ripples = [];
  const pts = [];

  function spawn() {
    const a = Math.random() * Math.PI * 2;
    const s = 0.45 + Math.random() * 1.05;
    return {
      x: Math.random() * w, y: Math.random() * h,
      vx: Math.cos(a) * s, vy: Math.sin(a) * s,
      r: 1.5 + Math.random() * 2.2, crimson: Math.random() < 0.85
    };
  }

  function resize() {
    w = canvas.width = window.innerWidth;
    h = canvas.height = window.innerHeight;
    if (!pts.length) for (let i = 0; i < targetCount; i++) pts.push(spawn());
  }

  function setDensity(n) {
    targetCount = Math.max(40, Math.min(180, parseInt(n, 10) || 115));
    while (pts.length < targetCount) pts.push(spawn());
    while (pts.length > targetCount) pts.pop();
  }

  window.addEventListener("resize", resize);
  window.addEventListener("mousemove", e => {
    pointer.vx = (e.clientX - pointer.x) * 0.35;
    pointer.vy = (e.clientY - pointer.y) * 0.35;
    pointer.x = e.clientX; pointer.y = e.clientY; pointer.active = true;
  });
  window.addEventListener("mousedown", e => {
    pulseBoost = Math.min(2.2, pulseBoost + 0.9);
    ripples.push({ x: e.clientX, y: e.clientY, r: 8, alpha: 0.65 });
  });
  window.addEventListener("mouseleave", () => { pointer.active = false; });

  function frame(now) {
    const t = (now || 0) * 0.001;
    ctx.clearRect(0, 0, w, h);
    pulseBoost *= 0.94;
    pointer.vx *= 0.85; pointer.vy *= 0.85;

    for (let k = ripples.length - 1; k >= 0; k--) {
      const rp = ripples[k];
      rp.r += 5.5; rp.alpha *= 0.94;
      ctx.beginPath(); ctx.arc(rp.x, rp.y, rp.r, 0, Math.PI * 2);
      ctx.strokeStyle = `rgba(255, 0, 34, ${rp.alpha * 0.45})`; ctx.lineWidth = 1.5; ctx.stroke();
      if (rp.alpha < 0.02) ripples.splice(k, 1);
    }

    for (let i = 0; i < pts.length; i++) {
      const p = pts[i];
      if (pointer.active) {
        const dx = pointer.x - p.x, dy = pointer.y - p.y;
        const d = Math.hypot(dx, dy), radius = 220;
        if (d < radius && d > 1) {
          const strength = Math.pow(1 - d / radius, 1.35) * 0.32;
          const nx = dx / d, ny = dy / d;
          if (mode === "attract") { p.vx += nx * strength - ny * strength * 0.4; p.vy += ny * strength + nx * strength * 0.4; }
          else if (mode === "pulse") { const wave = Math.sin(d * 0.045 - t * 6.5) * strength * 1.3; p.vx += nx * wave; p.vy += ny * wave; }
          else { p.vx -= nx * strength * 1.3; p.vy -= ny * strength * 1.3; }
        }
      }
      p.vx *= 0.982; p.vy *= 0.982;
      p.x = (p.x + p.vx + w) % w; p.y = (p.y + p.vy + h) % h;
      ctx.beginPath(); ctx.arc(p.x, p.y, p.r + pulseBoost * 0.4, 0, Math.PI * 2);
      ctx.fillStyle = p.crimson ? "rgba(255, 0, 34, 0.72)" : "rgba(255, 51, 85, 0.65)"; ctx.fill();
      for (let j = i + 1; j < pts.length; j++) {
        const q = pts[j];
        const dist = Math.hypot(p.x - q.x, p.y - q.y);
        if (dist < 130) {
          ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.lineTo(q.x, q.y);
          ctx.strokeStyle = `rgba(255, 0, 34, ${(1 - dist / 130) * 0.16})`; ctx.lineWidth = 1; ctx.stroke();
        }
      }
    }
    requestAnimationFrame(frame);
  }

  resize(); requestAnimationFrame(frame);
  return { setMode(m) { if (["repel","attract","pulse"].includes(m)) mode = m; }, setDensity, pulse() { pulseBoost = Math.min(2.2, pulseBoost + 0.9); } };
})();

// ─── State ───
let allGames = [], featuredGames = [], verifiedName = "", sessionUser = null;
let toastTimer = null, bootDismissed = false, welcomingName = false;
const messageQueue = []; let modalActive = false;

const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, m => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;" }[m]));

function toast(msg) { const el = $("toast"); if(!el) return; el.textContent = msg; el.classList.add("show"); clearTimeout(toastTimer); toastTimer = setTimeout(() => el.classList.remove("show"), 2400); }

// ─── Modal System ───
function openModal({ kicker = "CODEX-RETURNS", title = "", body = "", code = "", buttons = [] }) {
  return new Promise(resolve => {
    modalActive = true;
    $("modal-kicker").textContent = kicker;
    $("modal-title").textContent = title;
    $("modal-body").textContent = body;
    const codeEl = $("modal-code");
    if (code) { codeEl.textContent = code; codeEl.classList.remove("hidden"); }
    else { codeEl.textContent = ""; codeEl.classList.add("hidden"); }
    const actionsEl = $("modal-actions"); actionsEl.innerHTML = "";
    const resolved = (Array.isArray(buttons) && buttons.length) ? buttons : [{ label: "Sure", variant: "primary" }];
    resolved.forEach((btn, idx) => {
      const b = document.createElement("button"); b.type = "button"; b.textContent = btn.label || "Sure";
      b.className = (btn.variant === "ghost" || (idx > 0 && !btn.variant)) ? "btn-ghost compact" : "btn-primary compact";
      b.addEventListener("click", () => { $("modal-backdrop").classList.add("hidden"); modalActive = false; resolve(btn.label || "Sure"); drainMessageQueue(); });
      actionsEl.appendChild(b);
    });
    $("modal-backdrop").classList.remove("hidden");
  });
}

function drainMessageQueue() { if (modalActive || !messageQueue.length) return; const next = messageQueue.shift(); openModal({ kicker: `MESSAGE FROM ${String(next.from||"ADMIN").toUpperCase()}`, title: next.title||"Notice", body: next.body||"", buttons: next.buttons||[{label:"Sure",variant:"primary"}] }); }

window.onRemoteMessage = function(msg) { if (!msg) return; messageQueue.push(msg); drainMessageQueue(); };

function chooseRunModeModal(gameLabel, allowBrowser = true) {
  if (!allowBrowser) return Promise.resolve("app");
  return new Promise(resolve => {
    modalActive = true;
    $("modal-kicker").textContent = "LAUNCH TARGET";
    $("modal-title").textContent = `How do you want to run ${gameLabel}?`;
    $("modal-body").textContent = "Choose 'Run as App' for a pop-out window, or 'Run in Browser' to copy the localhost URL and paste it in your browser.";
    $("modal-code").classList.add("hidden");
    const actionsEl = $("modal-actions"); actionsEl.innerHTML = "";
    const btnApp = Object.assign(document.createElement("button"), { type: "button", className: "btn-primary compact", textContent: "Run as App" });
    const btnBrowser = Object.assign(document.createElement("button"), { type: "button", className: "btn-ghost compact", textContent: "Run in Browser" });
    const btnCancel = Object.assign(document.createElement("button"), { type: "button", className: "btn-ghost compact", textContent: "Cancel" });
    function done(choice) { $("modal-backdrop").classList.add("hidden"); modalActive = false; resolve(choice); drainMessageQueue(); }
    btnApp.onclick = () => done("app"); btnBrowser.onclick = () => done("browser"); btnCancel.onclick = () => done(null);
    actionsEl.append(btnApp, btnBrowser, btnCancel);
    $("modal-backdrop").classList.remove("hidden");
  });
}

// ─── Boot Splash ───
function finishBootSplash() { if (
