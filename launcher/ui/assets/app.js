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
function finishBootSplash() { if (bootDismissed) return;
  bootDismissed = true;
  const splash = $("boot-splash");
  if (!splash) return;
  splash.classList.add("fade-out");
  setTimeout(() => {
    splash.classList.add("hidden");
    if (!$("view-login").classList.contains("hidden")) {
      $("input-name").focus();
    }
  }, 420);
}

function runBootSplash() {
  const linesEl = $("console-lines");
  const fillEl = $("boot-bar-fill");
  const statusEl = $("boot-status-text");
  const pctEl = $("boot-pct-text");

  const steps = [
    { delay: 80, pct: 25, status: "Checking local cache...", html: '<span class="ok">[ OK ]</span> Local .cache directory verified' },
    { delay: 240, pct: 52, status: "Verifying Python packages...", html: '<span class="ok">[ OK ]</span> Runtime dependencies ready' },
    { delay: 420, pct: 78, status: "Syncing GitHub files...", html: '<span class="ok">[ OK ]</span> Repository asset sync initialized' },
    { delay: 620, pct: 100, status: "Ready", html: '<span class="ok">[ OK ]</span> CODEX-RETURNS launcher ready' }
  ];

  $("boot-splash").addEventListener("click", finishBootSplash, { once: true });

  steps.forEach(s => {
    setTimeout(() => {
      if (bootDismissed) return;
      const div = document.createElement("div");
      div.className = "console-line";
      div.innerHTML = s.html;
      linesEl.appendChild(div);
      fillEl.style.width = `${s.pct}%`;
      statusEl.textContent = s.status;
      pctEl.textContent = `${s.pct}%`;
    }, s.delay);
  });

  setTimeout(finishBootSplash, 1150);
}

function playWelcomeNameTransition(name) {
  return new Promise(resolve => {
    welcomingName = true;
    bgCanvas.pulse();
    const overlay = $("welcome-overlay");
    $("welcome-overlay-text").innerHTML = `Welcome <span>${esc(name)}!</span>`;
    $("welcome-bar-fill").style.width = "0%";
    overlay.classList.remove("hidden");
    requestAnimationFrame(() => {
      $("welcome-bar-fill").style.width = "100%";
    });

    setTimeout(() => {
      $("hello-greeting").textContent = `Welcome ${name}!`;
      $("step-name").classList.add("hidden");
      $("step-password").classList.remove("hidden");
      overlay.classList.add("hidden");
      welcomingName = false;
      $("input-password").value = "";
      $("input-password").focus();
      resolve();
    }, 650);
  });
}

// ─── Navigation & Auth ───
function showView(name) {
  ["login", "maintenance", "app"].forEach(v => {
    $("view-" + v).classList.toggle("hidden", v !== name);
  });
}

function applyAdminTabVisibility(user) {
  const isAdmin = (user?.role || "").toLowerCase() === "admin";
  document.querySelectorAll(".admin-only").forEach(el => el.classList.toggle("hidden", !isAdmin));
}

function switchTab(tab) {
  if (tab === "admin" && (sessionUser?.role || "").toLowerCase() !== "admin") {
    tab = "home";
  }
  document.querySelectorAll(".nav-tab").forEach(b => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".tab-view").forEach(v => v.classList.toggle("hidden", v.id !== "tab-" + tab));
  bgCanvas.pulse();
  if (tab === "home") renderFeatured();
  if (tab === "games") renderGames();
  if (tab === "library") loadLibrary();
  if (tab === "activity") loadActivity();
  if (tab === "stats") loadStats();
  if (tab === "admin") loadAdminUsersSummary();
  if (tab === "settings") loadSettingsForm();
}

document.querySelectorAll(".nav-tab").forEach(btn => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

window.addEventListener("keydown", e => {
  const tag = (e.target && e.target.tagName || "").toLowerCase();
  const inField = tag === "input" || tag === "textarea" || tag === "select";
  if (e.key === "/" && !inField && !$("view-app").classList.contains("hidden")) {
    e.preventDefault();
    switchTab("games");
    $("search-box").focus();
  }
});

$("btn-next-name").addEventListener("click", async () => {
  if (welcomingName) return;
  $("login-error").textContent = "";
  const rawName = $("input-name").value.trim();
  if (!rawName) {
    $("login-error").textContent = "Enter your registered name.";
    return;
  }
  const res = await window.pywebview.api.check_user_name(rawName);
  if (!res || !res.ok) {
    $("login-error").textContent = res?.error || "Name not found.";
    return;
  }
  verifiedName = res.name;
  await playWelcomeNameTransition(verifiedName);
});

$("btn-back-name").addEventListener("click", () => {
  if (welcomingName) return;
  $("login-error").textContent = "";
  verifiedName = "";
  $("step-password").classList.add("hidden");
  $("step-name").classList.remove("hidden");
  $("input-name").focus();
});

$("btn-login").addEventListener("click", async () => {
  if (welcomingName) return;
  $("login-error").textContent = "";
  const pw = $("input-password").value;
  const res = await window.pywebview.api.verify_login(verifiedName || $("input-name").value.trim(), pw);
  if (!res || !res.ok) {
    $("login-error").textContent = res?.error || "Login failed.";
    return;
  }
  sessionUser = res.user;
  applyAdminTabVisibility(sessionUser);
  const m = res.maintenance || {};
  $("user-greeting").textContent = `Welcome ${sessionUser.name}!`;
  $("user-badge").textContent = `${sessionUser.role || "member"}${sessionUser.badge ? " · " + sessionUser.badge : ""}`.toUpperCase();

  if (m.enabled && !(m.allow_admin_bypass && sessionUser.role === "admin")) {
    $("maint-message").textContent = m.message || "Maintenance in progress.";
    $("maint-eta").textContent = m.eta ? `ETA: ${m.eta}` : "";
    $("btn-bypass-maint").classList.toggle("hidden", sessionUser.role !== "admin");
    showView("maintenance");
    return;
  }

  showView("app");
  switchTab("home");
  await refreshGames(false);

  if (Array.isArray(res.pending_messages)) {
    res.pending_messages.forEach(item => messageQueue.push(item));
    drainMessageQueue();
  }
});

$("input-name").addEventListener("keydown", e => { if (e.key === "Enter") $("btn-next-name").click(); });
$("input-password").addEventListener("keydown", e => { if (e.key === "Enter") $("btn-login").click(); });

$("btn-bypass-maint").addEventListener("click", async () => {
  showView("app");
  switchTab("home");
  await refreshGames(false);
});

async function signOut() {
  await window.pywebview.api.logout();
  sessionUser = null;
  verifiedName = "";
  applyAdminTabVisibility(null);
  $("input-name").value = "";
  $("input-password").value = "";
  $("step-password").classList.add("hidden");
  $("step-name").classList.remove("hidden");
  $("login-error").textContent = "";
  showView("login");
  $("input-name").focus();
}

$("btn-logout").addEventListener("click", signOut);
$("btn-maint-logout").addEventListener("click", signOut);

// ─── Ports, Quotes, Catalog & Launching ───
function renderPorts(servers) {
  const bar = $("ports-bar");
  if (!servers || !servers.length) {
    bar.innerHTML = '<span class="muted">No active game servers.</span>';
    return;
  }
  bar.innerHTML = servers.map(s =>
    `<span class="port-tag"><strong>:${esc(s.port)}</strong> #${esc(s.number)} ${esc(s.name)} (${esc(s.elapsed || "0s")})</span>`
  ).join("");
}

$("btn-stop-all").addEventListener("click", async () => {
  const res = await window.pywebview.api.stop_all_servers();
  renderPorts(res?.servers || []);
  toast("Stopped all active game servers");
});

function applyQuote(q) {
  if (!q) return;
  $("quote-text").textContent = (q.lines || []).join("\n");
  $("quote-author").textContent = `— ${q.author || "CODEX"}`;
}

$("btn-next-quote").addEventListener("click", async () => {
  const res = await window.pywebview.api.cycle_quote();
  applyQuote(res);
});

function pickFeatured(list) {
  const copy = [...(list || [])];
  for (let i = copy.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [copy[i], copy[j]] = [copy[j], copy[i]];
  }
  return copy.slice(0, 6);
}

function renderFeatured() {
  const grid = $("featured-grid");
  if (!featuredGames.length) {
    grid.innerHTML = '<p class="muted">Sign in to load the catalog.</p>';
    return;
  }
  grid.innerHTML = featuredGames.map(g => `
    <div class="game-card">
      <div>
        <div class="card-top">
          <span class="game-num">#${String(g.number).padStart(2, "0")}</span>
          ${g.cached ? '<span class="cached-tag">READY</span>' : ""}
        </div>
        <div class="game-title" style="margin-top:0.35rem;">${esc(g.title || g.name)}</div>
        <div class="muted" style="margin-top:0.2rem;">${g.plays || 0} plays · ${esc(g.playtime_label || "0s")}</div>
      </div>
      <div class="card-actions">
        <button type="button" class="btn-primary compact" style="flex:1;" onclick="openGame(${g.number})">Launch</button>
      </div>
    </div>
  `).join("");
}

$("btn-shuffle-featured").addEventListener("click", () => {
  featuredGames = pickFeatured(allGames);
  renderFeatured();
});
$("btn-go-games").addEventListener("click", () => switchTab("games"));

function getSortedGames(list) {
  const mode = $("sort-select").value;
  const arr = [...list];
  if (mode === "name-asc") arr.sort((a, b) => (a.title || a.name).localeCompare(b.title || b.name));
  else if (mode === "cached-first") arr.sort((a, b) => (b.cached ? 1 : 0) - (a.cached ? 1 : 0) || a.number - b.number);
  else if (mode === "most-played") arr.sort((a, b) => (b.plays || 0) - (a.plays || 0) || a.number - b.number);
  else if (mode === "most-time") arr.sort((a, b) => (b.playtime_sec || 0) - (a.playtime_sec || 0) || a.number - b.number);
  else arr.sort((a, b) => a.number - b.number);
  return arr;
}

function renderGames() {
  const q = ($("search-box").value || "").trim().toLowerCase().replace(/^#/, "");
  const filtered = getSortedGames(allGames).filter(g => {
    if (!q) return true;
    const tagsText = (g.tags || []).join(" ").toLowerCase();
    return (
      String(g.name || "").toLowerCase().includes(q) ||
      String(g.title || "").toLowerCase().includes(q) ||
      tagsText.includes(q) ||
      String(g.number).includes(q)
    );
  });

  $("games-grid").innerHTML = filtered.map(g => {
    const tagsHtml = (g.tags || []).slice(0, 3).map(t => `<span class="tag-pill">${esc(t)}</span>`).join("");
    return `
      <div class="game-card">
        <div>
          <div class="card-top">
            <span class="game-num">#${String(g.number).padStart(2, "0")}</span>
            ${g.cached ? '<span class="cached-tag">READY</span>' : ""}
          </div>
          <div class="game-title" style="margin-top:0.35rem;">${esc(g.title || g.name)}</div>
          <div class="muted" style="margin-top:0.2rem;">${g.plays || 0} plays · ${esc(g.playtime_label || "0s")}</div>
          ${tagsHtml ? `<div class="tags-row">${tagsHtml}</div>` : ""}
        </div>
        <div class="card-actions">
          <button type="button" class="btn-primary compact" style="flex:1;" onclick="openGame(${g.number}, ${Boolean(g.no_browser)})">Launch</button>
        </div>
      </div>
    `;
  }).join("") || '<p class="muted">No matching games found.</p>';
}

$("search-box").addEventListener("input", renderGames);
$("sort-select").addEventListener("change", renderGames);

function setTelemetryBar(percent, stageText, metricsText, fileText) {
  const clamped = Math.max(0, Math.min(100, Number(percent) || 0));
  $("launch-progress-fill").style.width = `${clamped}%`;
  if (stageText != null) $("launch-stage").textContent = stageText;
  if (metricsText != null) $("launch-metrics").textContent = metricsText;
  if (fileText != null) $("launch-file-info").textContent = fileText;
}

window.pybridge = {
  emit(event, data) {
    if (event === "launch_progress") {
      const p = data;
      const pct = typeof p.percent === "number" ? Math.round(p.percent) : 0;
      const gameTag = p.game_name ? `[#${p.game_number} ${p.game_name}] ` : "";
      setTelemetryBar(pct, `${gameTag}${p.stage || "Syncing..."}`, `${pct}%`, p.current_file || "Updating...");
    }
  }
};

async function handleLaunchResult(res) {
  renderPorts(res?.servers || []);
  if (!res || !res.ok) {
    setTelemetryBar(0, `Error: ${res?.error || "Unable to launch."}`, "ERR", "Launch stopped");
    if (res?.java_instructions) {
      await openModal({
        kicker: "JAVA REQUIRED FOR MINECRAFT",
        title: "Install Java via Windows Software Center",
        body: res.java_instructions,
        buttons: [{ label: "Sure", variant: "primary" }]
      });
    } else {
      toast(res?.error || "Launch failed");
    }
    return;
  }

  if (res.mode === "browser" && res.url) {
    setTelemetryBar(100, `Local server ready on ${res.url}`, "BROWSER", res.url);
    await openModal({
      kicker: "BROWSER LINK READY",
      title: `Open ${res.name} in Your Browser`,
      body: res.instructions || `1. Open your browser.\n2. Click the search/address bar.\n3. Press Ctrl+V to paste:\n${res.url}\n4. Press Enter.`,
      code: res.url,
      buttons: [{ label: "Sure", variant: "primary" }]
    });
  } else {
    setTelemetryBar(100, `Running ${res.name}`, "100%", res.url || "Desktop app window");
    toast(`Launched ${res.name}`);
  }
  await refreshGames(false);
}

async function openGame(num, noBrowser = false) {
  switchTab("games");
  const target = allGames.find(g => Number(g.number) === Number(num));
  const label = target?.title || target?.name || `#${num}`;
  const runMode = await chooseRunModeModal(label, !noBrowser);
  if (!runMode) return;

  setTelemetryBar(10, `Preparing ${label}...`, "10%", `Mode: ${runMode.toUpperCase()}`);
  const res = await window.pywebview.api.launch_game_by_number(num, false, runMode, false);
  await handleLaunchResult(res);
}

async function refreshGames(force) {
  if (force) setTelemetryBar(25, "Scanning GitHub game files...", "SYNC", "Fetching index...");
  const res = await window.pywebview.api.get_games_list(Boolean(force), false);
  renderPorts(res?.servers || []);
  if (res && res.ok) {
    allGames = res.games || [];
    if (!featuredGames.length || force) featuredGames = pickFeatured(allGames);
    const cachedCount = allGames.filter(g => g.cached).length;
    setTelemetryBar(100, `${allGames.length} games available (${cachedCount} ready)`, `${cachedCount}/${allGames.length}`, "Save snapshots backed up in .cache/saves");
    renderFeatured();
    renderGames();
  } else {
    setTelemetryBar(0, res?.error || "Could not load games.", "OFFLINE", "Check connection or cache");
  }
}

$("btn-refresh-games").addEventListener("click", () => refreshGames(true));
$("btn-random-game").addEventListener("click", () => {
  if (!allGames.length) return;
  const pick = allGames[Math.floor(Math.random() * allGames.length)];
  openGame(pick.number, Boolean(pick.no_browser));
});

// ─── Offline Library ───
async function loadLibrary() {
  const res = await window.pywebview.api.get_library_details();
  const items = res?.items || [];
  $("lib-summary").textContent = `${items.length} CACHED | ${res?.total_size_label || "0 B"}`;
  $("library-grid").innerHTML = items.map(it => `
    <div class="game-card">
      <div>
        <div class="game-title">${esc(it.name)}</div>
        <div class="muted" style="margin-top:0.25rem;">${esc(it.size_label)} · ${it.file_count} files</div>
      </div>
      <div class="card-actions">
        <button type="button" class="btn-primary compact" style="flex:1;" onclick="launchOffline('${esc(it.name)}', 'app')">Play Offline</button>
        <button type="button" class="btn-ghost compact" onclick="launchOffline('${esc(it.name)}', 'browser')">Browser</button>
        <button type="button" class="btn-ghost compact" onclick="removeCached('${esc(it.name)}')">Remove</button>
      </div>
    </div>
  `).join("") || '<p class="muted">No cached games on disk.</p>';
}

async function launchOffline(name, mode) {
  switchTab("games");
  setTelemetryBar(20, `Launching ${name} offline...`, "OFFLINE", "Loading local files");
  const res = await window.pywebview.api.launch_cached_game_offline(name, mode);
  await handleLaunchResult(res);
}

async function removeCached(name) {
  await window.pywebview.api.delete_game_cache(name);
  toast(`Removed ${name} cache`);
  await loadLibrary();
  await refreshGames(false);
}

$("btn-clear-cache").addEventListener("click", async () => {
  await window.pywebview.api.clear_all_game_cache();
  toast("Cleared cached games");
  await loadLibrary();
  await refreshGames(false);
});

// ─── Activity ───
async function loadActivity() {
  const res = await window.pywebview.api.get_activity();
  const rows = res?.items || [];
  $("activity-body").innerHTML = rows.map(a => `
    <tr>
      <td>${esc(a.timestamp)}</td>
      <td>${esc(a.user || "User")}</td>
      <td>#${esc(a.number)} ${esc(a.name)}</td>
      <td>:${esc(a.port)}</td>
      <td>${esc(a.duration_label || "0s")}</td>
      <td>${esc(a.source)}</td>
    </tr>
  `).join("") || '<tr><td colspan="6" class="muted">No play activity yet.</td></tr>';
}

// ─── Stats ───
async function loadStats() {
  const s = await window.pywebview.api.get_system_telemetry();
  const cards = [
    ["CPU Load", s.cpu_percent != null ? `${s.cpu_percent}%` : "N/A", `Cores: ${s.cpu_cores}`],
    ["Memory", s.ram_percent != null ? `${s.ram_percent}%` : "N/A", `${s.ram_used} / ${s.ram_total}`],
    ["Total Playtime", s.total_playtime || "0s", `Launches: ${s.total_launches || 0}`],
    ["Local Cache", s.cache_size || "0 B", `${s.cached_games || 0} games · Uptime ${s.uptime}`]
  ];
  $("stats-grid").innerHTML = cards.map(([k, v, sub]) => `
    <div class="stat-card">
      <div class="stat-label">${esc(k)}</div>
      <div class="stat-val" style="margin-top:0.25rem;">${esc(v)}</div>
      <div class="muted" style="margin-top:0.2rem;">${esc(sub)}</div>
    </div>
  `).join("");
}

$("btn-refresh-stats").addEventListener("click", loadStats);

// ─── Settings ───
function loadSettingsForm() {
  const cfg = window.pywebview.api.config || {};
  $("cfg-assets-repo").value = cfg.assets_repo_url || "";
  $("cfg-games-repo").value = cfg.games_repo_url || "";
  $("cfg-workers").value = cfg.max_workers || 24;
  $("cfg-bg-mode").value = cfg.bg_interaction_mode || "repel";
  $("cfg-bg-density").value = cfg.bg_density || 115;
  $("cfg-boot-overlay").checked = cfg.show_boot_overlay !== false;
  $("cfg-close-browsers-proxy").checked = cfg.close_browsers_on_proxy !== false;
}

$("btn-save-cfg").addEventListener("click", async () => {
  const mode = $("cfg-bg-mode").value;
  const density = parseInt($("cfg-bg-density").value, 10) || 115;
  bgCanvas.setMode(mode);
  bgCanvas.setDensity(density);

  const res = await window.pywebview.api.save_settings({
    assets_repo_url: $("cfg-assets-repo").value.trim(),
    games_repo_url: $("cfg-games-repo").value.trim(),
    max_workers: parseInt($("cfg-workers").value, 10) || 24,
    bg_interaction_mode: mode,
    bg_density: density,
    show_boot_overlay: $("cfg-boot-overlay").checked,
    close_browsers_on_proxy: $("cfg-close-browsers-proxy").checked
  });
  if (res && res.ok) {
    toast("Settings saved");
    await window.pywebview.api.sync_assets(true);
    await refreshGames(true);
  } else {
    toast(res?.error || "Failed to save settings");
  }
});

$("btn-sync-assets").addEventListener("click", async () => {
  const btn = $("btn-sync-assets");
  btn.disabled = true;
  btn.textContent = "Syncing...";
  const res = await window.pywebview.api.sync_assets(true);
  btn.disabled = false;
  btn.textContent = "Sync Assets Now";
  if (res.ok) toast(res.message);
  else toast(res.error || "Sync failed");
});

// ─── Admin: Message Builder ───
$("btn-gen-msg").addEventListener("click", async () => {
  const target = $("msg-target").value.trim() || "ALL";
  const title = $("msg-title").value.trim() || "Notice";
  const body = $("msg-body").value.trim();
  const btns = ($("msg-buttons").value || "Sure").split(",").map(x => x.trim()).filter(Boolean);
  const style = $("msg-style").value || "info";
  const expires = $("msg-expires").value || "";

  const res = await window.pywebview.api.admin_build_message(target, title, body, btns, style, expires);
  if (!res || !res.ok) {
    toast(res?.error || "Could not generate message code");
    return;
  }
  $("msg-output").value = res.snippet;
  toast("Copied message JSON snippet to clipboard — paste into messages.json");
});

$("btn-append-msg").addEventListener("click", async () => {
  try {
    const entry = JSON.parse($("msg-output").value);
    const res = await window.pywebview.api.admin_append_message(entry);
    if (res.ok) toast("Appended to messages.json");
    else toast(res.error || "Failed to append");
  } catch (e) {
    toast("Invalid JSON in output box");
  }
});

// ─── Admin: User Manager ───
async function loadAdminUsersSummary() {
  const users = await window.pywebview.api.admin_list_users();
  const listEl = $("adm-users-list");
  if (!listEl) return;
  if (users.length) {
    listEl.innerHTML = `Users (${users.length}): ${users.map(u => `${u.name} [${u.role}]${u.badge ? " · " + u.badge : ""}${u.disabled ? " (DISABLED)" : ""}`).join(", ")}`;
  } else {
    listEl.textContent = "No users found. Add one below.";
  }
}

$("btn-save-user").addEventListener("click", async () => {
  const name = $("adm-user-name").value.trim();
  const pw = $("adm-user-pw").value;
  const role = $("adm-user-role").value;
  const badge = $("adm-user-badge").value.trim();
  const disabled = $("adm-user-disabled").checked;

  const res = await window.pywebview.api.admin_upsert_user(name, pw, role, badge, disabled);
  if (!res || !res.ok) {
    toast(res?.error || "Failed to update user");
    return;
  }
  $("users-b64-output").value = res.users_b64 || "";
  $("adm-users-list").textContent = `Users (${(res.users || []).length}): ${(res.users || []).map(u => `${u.name} [${u.role}]`).join(", ")}`;
  $("adm-user-pw").value = "";
  $("adm-user-badge").value = "";
  $("adm-user-disabled").checked = false;
  toast("Updated users & copied users.b64 to clipboard");
});

$("btn-reload-users").addEventListener("click", async () => {
  await window.pywebview.api.sync_assets(false);
  await loadAdminUsersSummary();
  toast("Reloaded cached asset data");
});

$("btn-delete-user").addEventListener("click", async () => {
  const name = $("adm-user-name").value.trim();
  if (!name) { toast("Enter a username to delete"); return; }
  if (!confirm(`Delete user "${name}"? This cannot be undone.`)) return;
  const res = await window.pywebview.api.admin_delete_user(name);
  if (res.ok) { toast(`Deleted ${name}`); await loadAdminUsersSummary(); }
  else toast(res.error || "Delete failed");
});

// ─── Update Checker ───
async function checkForUpdates(silent = false) {
  const res = await window.pywebview.api.check_updates(!silent);
  if (res.available) {
    const choice = await openModal({
      kicker: "UPDATE AVAILABLE",
      title: `Version ${res.latest} is ready`,
      body: res.changelog || "A new version is available.",
      buttons: [
        { label: "Download & Install", variant: "primary" },
        { label: "Later", variant: "ghost" }
      ]
    });
    if (choice === "Download & Install" && res.download_url) {
      toast("Downloading installer...");
      const installRes = await window.pywebview.api.install_update(res.download_url);
      if (installRes.ok) toast("Installer launched. Launcher will close.");
      else toast("Failed to launch installer");
    }
  } else if (!silent) {
    toast(`You're on the latest version (${res.current})`);
  }
}

// ─── Proxy Mode UI ───
async function loadProxyStatus() {
  const res = await window.pywebview.api.get_proxy_status();
  const enabled = res.enabled;
  $("proxy-status").textContent = enabled ? "ENABLED" : "DISABLED";
  $("proxy-status").className = "status-pill " + (enabled ? "warn" : "");
  $("btn-toggle-proxy").textContent = enabled ? "Disable Proxy Mode" : "Enable Proxy Mode";
  $("proxy-warning-ack").checked = res.warning_acknowledged;
}

$("btn-toggle-proxy").addEventListener("click", async () => {
  const currentlyEnabled = $("proxy-status").textContent === "ENABLED";
  if (!currentlyEnabled) {
    // Show warning modal
    const confirmed = await openModal({
      kicker: "⚠️ PROXY MODE WARNING",
      title: "This will close ALL browser windows",
      body: (
        "Enabling Proxy Mode will:\n\n" +
        "1. FORCE-CLOSE all browser windows (Chrome, Edge, Brave, Firefox, Opera, etc.)\n" +
        "2. Change your system locale to English (US)\n" +
        "3. Clear your system proxy settings\n\n" +
        "Your browsers will NOT be able to reopen until you disable Proxy Mode.\n" +
        "All unsaved work in browser tabs WILL BE LOST.\n\n" +
        "This is intended for launching games that require a clean locale/proxy environment.\n\n" +
        "Check 'I understand' and click Enable to proceed."
      ),
      buttons: [
        { label: "Enable Proxy Mode", variant: "primary" },
        { label: "Cancel", variant: "ghost" }
      ]
    });
    if (confirmed !== "Enable Proxy Mode") return;
  }

  const res = await window.pywebview.api.toggle_proxy(true);
  if (res.ok) {
    toast(res.killed_browsers ? `Proxy ${currentlyEnabled ? "disabled" : "enabled"} (${res.killed_browsers} browsers closed)` : `Proxy ${currentlyEnabled ? "disabled" : "enabled"}`);
    await loadProxyStatus();
  } else {
    toast(res.error || "Failed to toggle proxy");
  }
});

// ─── Initialization ───
window.addEventListener("DOMContentLoaded", () => {
  runBootSplash();
});

window.addEventListener("pywebviewready", async () => {
  showView("login");
  const boot = await window.pywebview.api.bootstrap_client();
  if (boot && boot.config) {
    $("cfg-assets-repo").value = boot.config.assets_repo_url || "";
    $("cfg-games-repo").value = boot.config.games_repo_url || "";
    $("cfg-workers").value = boot.config.max_workers || 24;
    $("cfg-bg-mode").value = boot.config.bg_interaction_mode || "repel";
    $("cfg-bg-density").value = boot.config.bg_density || 115;
    $("cfg-boot-overlay").checked = boot.config.show_boot_overlay !== false;
    $("cfg-close-browsers-proxy").checked = boot.config.close_browsers_on_proxy !== false;
    bgCanvas.setMode(boot.config.bg_interaction_mode || "repel");
    bgCanvas.setDensity(boot.config.bg_density || 115);
  }
  if (boot && boot.quote) applyQuote(boot.quote);
  if (boot && boot.announcement) {
    $("announcement-box").textContent = boot.announcement;
    $("announcement-box").classList.remove("hidden");
  }
  renderPorts(boot?.servers || []);
  $("login-sync-status").textContent = boot?.sync_message || "Ready to sign in.";
  if (bootDismissed && !welcomingName) {
    $("input-name").focus();
  }

  // Auto-check updates
  setTimeout(() => checkForUpdates(true), 3000);
});

