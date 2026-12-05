/* SkyForge animated dashboard.
 * Reads data/skyforge.json (written by `skyforge export-web` from real MILP solves) and flies the solved
 * schedule over a neon map of the contiguous United States. No dependencies, no server.
 */
(() => {
  "use strict";

  const C = {
    green: "#00ff9c", blue: "#2f7bff", cyan: "#22e4ff", purple: "#a855f7",
    fuchsia: "#ff2bd6", lime: "#e6ff3d", ink: "#e8ecff", muted: "#8a90b2", dim: "#4b5175",
  };
  const FLEET_RGB = [[255, 43, 214], [34, 228, 255], [0, 255, 156], [230, 255, 61], [168, 85, 247]];
  const RED = [255, 59, 92];
  const DAY = 1440;
  const params = new URLSearchParams(location.search);
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const $ = (id) => document.getElementById(id);
  const lerp = (a, b, t) => a + (b - a) * t;
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
  const pct = (v, d = 1) => `${(v * 100).toFixed(d)}%`;
  const rgba = (rgb, a) => `rgba(${rgb[0] | 0},${rgb[1] | 0},${rgb[2] | 0},${a})`;
  const wrap = (m) => ((m % DAY) + DAY) % DAY;
  const hhmm = (m) => { m = wrap(Math.floor(m)); return `${String((m / 60) | 0).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`; };
  function M(v, d = 2) {
    const a = Math.abs(v), s = v < 0 ? "−" : "";
    if (a >= 1e6) return `${s}${(a / 1e6).toFixed(d)}M`;
    if (a >= 1e3) return `${s}${(a / 1e3).toFixed(a >= 1e5 ? 0 : 1)}k`;
    return `${s}${a.toFixed(0)}`;
  }

  /* ------------------------------------------------------------------ matrix rain */
  function startRain() {
    const cv = $("rain"), ctx = cv.getContext("2d");
    const glyphs = "アイウエオカキクケコサシスセソタチツテトナニヌネノ0123456789ΣΔπ∞<>{}=+".split("");
    let cols = [], size = 16;
    const resize = () => { cv.width = innerWidth; cv.height = innerHeight; cols = Array.from({ length: Math.ceil(cv.width / size) }, () => Math.random() * -50); };
    resize(); addEventListener("resize", resize);
    let last = 0;
    const tick = (ts) => {
      if (ts - last > 55) {
        last = ts;
        ctx.fillStyle = "rgba(4,5,10,0.12)"; ctx.fillRect(0, 0, cv.width, cv.height);
        ctx.font = `${size - 2}px monospace`;
        cols.forEach((y, i) => {
          ctx.fillStyle = Math.random() < 0.04 ? C.fuchsia : Math.random() < 0.08 ? C.cyan : C.green;
          ctx.fillText(glyphs[(Math.random() * glyphs.length) | 0], i * size, y * size);
          cols[i] = y * size > cv.height && Math.random() > 0.975 ? 0 : y + 1;
        });
      }
      if (!reduceMotion) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }

  /* ------------------------------------------------------------------ state */
  const state = {
    data: null, view: "base", clock: Number(params.get("t")) || 21 * 60 + 40, speed: 40, paused: false,
    kpi: {}, transition: null, changedAt: 0, changed: new Set(),
  };
  const scenario = (name = state.view) => state.data.scenarios[name];

  function setView(name) {
    const prev = state.view;
    state.view = name;
    const s = scenario(), p = scenario(prev);
    state.changed = new Set(s.flights.map((r, i) => (r[0] !== p.flights[i][0] ? i : -1)).filter((i) => i >= 0));
    state.changedAt = performance.now();
    state.transition = { from: { ...state.kpi }, start: performance.now(), dur: reduceMotion ? 1 : 1100 };
    document.querySelectorAll("#scenarioButtons button").forEach((b) => b.classList.toggle("on", b.dataset.view === name));
    document.querySelectorAll(".cost-row").forEach((r) => r.classList.toggle("on", r.dataset.view === name));
    $("mapSub").textContent = `${s.label} · ${s.kpis.flights_flown} of ${state.data.flights.length} sections flown`;
    renderFleet(); buildHub(); buildAirborne(); typeExplanation(); renderKpiSubs();
  }

  function kpiTargets() {
    const k = scenario().kpis, base = state.data.scenarios.base.kpis;
    const used = Object.values(k.aircraft_used).reduce((a, b) => a + b, 0);
    return {
      carried: k.piece_legs_carried, cost: k.total_cost, captured: k.demand_captured,
      spill1: k.piece_legs_spilled_1da, used, cancelled: k.cancelled_flights.length, delta: k.total_cost - base.total_cost,
    };
  }
  function stepTransition(now) {
    const tr = state.transition; if (!tr) return;
    const t = ease(clamp((now - tr.start) / tr.dur, 0, 1)), tg = kpiTargets();
    for (const k in tg) state.kpi[k] = lerp(tr.from[k] ?? 0, tg[k], t);
    updateKpis();
    if (t >= 1) state.transition = null;
  }

  /* ------------------------------------------------------------------ KPIs */
  const KPIS = [
    ["carried", "Piece-legs carried / day", C.cyan, (v) => M(v)],
    ["cost", "Daily cost", C.fuchsia, (v) => M(v)],
    ["captured", "Tons captured", C.green, (v) => pct(v, 1)],
    ["spill1", "Next-Day Air spilled", C.lime, (v) => M(v)],
    ["used", "Aircraft in use", C.purple, (v) => `${Math.round(v)}`],
    ["cancelled", "Sections cancelled", C.blue, (v) => `${Math.round(v)}`],
  ];
  function buildKpis() {
    $("kpis").innerHTML = KPIS.map(([key, label, color]) =>
      `<div class="kpi" style="--accent:${color}"><div class="k">${label}</div><div class="v" id="kv-${key}">–</div><div class="s" id="ks-${key}">&nbsp;</div></div>`).join("");
  }
  function updateKpis() { for (const [key, , , f] of KPIS) $(`kv-${key}`).textContent = f(state.kpi[key] ?? 0); }
  function renderKpiSubs() {
    const s = scenario(), k = s.kpis, d = state.data, base = d.scenarios.base.kpis;
    const avail = Object.values(s.fleet_available).reduce((a, b) => a + b, 0);
    $("ks-carried").textContent = `of ${M(k.piece_legs_offered)} offered · ${M(k.tons_carried, 1)} t`;
    $("ks-cost").innerHTML = state.view === "base" ? "operating + spill + cancellations" : `<span class="up">${k.total_cost - base.total_cost >= 0 ? "+" : ""}${M(k.total_cost - base.total_cost)}</span> vs base`;
    $("ks-captured").textContent = `${M(k.tons_offered, 1)} t offered across ${d.flights.length} sections`;
    $("ks-spill1").textContent = `2-Day Air spilled ${M(k.piece_legs_spilled_2da)} piece-legs`;
    $("ks-used").textContent = `of ${avail} available`;
    $("ks-cancelled").textContent = k.cancelled_flights.length ? "MILP chose to cancel rather than breach a limit" : "every section flies";
  }

  /* ------------------------------------------------------------------ map */
  const map = { cv: null, ctx: null, us: null, routes: {}, st: {}, hover: null };

  function computeScreen() {
    const d = state.data, us = map.us;
    map.routes = {};
    for (const [key, path] of Object.entries(d.routes)) {
      const pts = path.map(([x, y]) => us.toScreen(x, y));
      const cum = [0];
      for (let i = 1; i < pts.length; i++) cum.push(cum[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
      map.routes[key] = { pts, cum, len: cum[cum.length - 1] };
    }
    map.st = {};
    for (const s of d.stations) { const [sx, sy] = us.toScreen(s.x, s.y); map.st[s.code] = { ...s, sx, sy }; }
  }
  function pointAt(r, t) {
    const target = t * r.len, cum = r.cum;
    let i = 1;
    while (i < cum.length - 1 && cum[i] < target) i++;
    const seg = cum[i] - cum[i - 1] || 1, u = clamp((target - cum[i - 1]) / seg, 0, 1);
    const a = r.pts[i - 1], b = r.pts[i];
    return [lerp(a[0], b[0], u), lerp(a[1], b[1], u), Math.atan2(b[1] - a[1], b[0] - a[0])];
  }
  const elapsed = (f, clock) => wrap(clock - f.dep);
  const airborne = (f, clock) => elapsed(f, clock) < f.block;

  function drawPlane(ctx, x, y, ang, size, rgb) {
    ctx.save(); ctx.translate(x, y); ctx.rotate(ang);
    ctx.fillStyle = rgba(rgb, 1); ctx.shadowColor = rgba(rgb, 0.9); ctx.shadowBlur = 8;
    ctx.beginPath();
    ctx.moveTo(size * 1.3, 0); ctx.lineTo(-size * 0.4, size * 0.22); ctx.lineTo(-size * 0.5, size * 1.0); ctx.lineTo(-size * 0.8, size * 1.0);
    ctx.lineTo(-size * 0.7, size * 0.2); ctx.lineTo(-size * 1.1, size * 0.18); ctx.lineTo(-size * 1.25, size * 0.5); ctx.lineTo(-size * 1.4, size * 0.5);
    ctx.lineTo(-size * 1.3, 0);
    ctx.lineTo(-size * 1.4, -size * 0.5); ctx.lineTo(-size * 1.25, -size * 0.5); ctx.lineTo(-size * 1.1, -size * 0.18); ctx.lineTo(-size * 0.7, -size * 0.2);
    ctx.lineTo(-size * 0.8, -size * 1.0); ctx.lineTo(-size * 0.5, -size * 1.0); ctx.lineTo(-size * 0.4, -size * 0.22); ctx.closePath();
    ctx.fill(); ctx.restore();
  }

  function rampAt(hub, clock) {
    const prof = scenario().hub_ground[hub]; if (!prof) return 0;
    return prof[Math.min(prof.length - 1, Math.floor(wrap(clock) / state.data.profile_step))];
  }

  function drawMap(now) {
    const { ctx, us } = map, d = state.data, s = scenario();
    ctx.setTransform(us.dpr, 0, 0, us.dpr, 0, 0);
    ctx.clearRect(0, 0, us.w, us.h);
    us.drawBase(ctx);
    const z = Math.sqrt(us.zoom), clock = state.clock;
    // all routes, faint
    ctx.lineWidth = 0.7; ctx.strokeStyle = "rgba(140,150,230,0.10)";
    for (const r of Object.values(map.routes)) { ctx.beginPath(); r.pts.forEach((p, j) => (j ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1]))); ctx.stroke(); }
    const flash = clamp(1 - (now - state.changedAt) / 1800, 0, 1);
    const sizes = d.fleet.map((f) => (2.6 + 4.2 * Math.sqrt(f.capacity / 100)) * z);
    let up = 0;
    d.flights.forEach((f, i) => {
      if (!airborne(f, clock)) return;
      const r = map.routes[`${f.origin}-${f.dest}`], row = s.flights[i], t = elapsed(f, clock) / f.block;
      const [x, y, ang] = pointAt(r, t);
      if (row[0] < 0) { // cancelled: red dashed ghost
        ctx.setLineDash([4, 4]); ctx.strokeStyle = rgba(RED, 0.55 + 0.3 * Math.sin(now / 200)); ctx.lineWidth = 1.2;
        ctx.beginPath(); r.pts.forEach((p, j) => (j ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1]))); ctx.stroke(); ctx.setLineDash([]);
        ctx.strokeStyle = rgba(RED, 0.9); ctx.lineWidth = 2;
        ctx.beginPath(); ctx.moveTo(x - 4, y - 4); ctx.lineTo(x + 4, y + 4); ctx.moveTo(x + 4, y - 4); ctx.lineTo(x - 4, y + 4); ctx.stroke();
        return;
      }
      up++;
      const rgb = FLEET_RGB[row[0] % FLEET_RGB.length];
      // trail from origin to aircraft
      ctx.strokeStyle = rgba(rgb, 0.28); ctx.lineWidth = 1.1 * z; ctx.beginPath();
      const tgt = t * r.len; let started = false;
      for (let j = 0; j < r.pts.length && r.cum[j] <= tgt; j++) { const p = r.pts[j]; if (!started) { ctx.moveTo(p[0], p[1]); started = true; } else ctx.lineTo(p[0], p[1]); }
      ctx.lineTo(x, y); ctx.stroke();
      if (row[2] < row[1] - 0.05) { // spilling: red halo
        ctx.strokeStyle = rgba(RED, 0.75); ctx.lineWidth = 1.4; ctx.beginPath(); ctx.arc(x, y, sizes[row[0]] + 4, 0, Math.PI * 2); ctx.stroke();
      }
      if (flash > 0 && state.changed.has(i)) {
        ctx.strokeStyle = `rgba(230,255,61,${flash})`; ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(x, y, sizes[row[0]] + 7 * (1.4 - flash), 0, Math.PI * 2); ctx.stroke();
      }
      drawPlane(ctx, x, y, ang, sizes[row[0]], rgb);
    });
    // stations
    us.drawAirports(ctx, now);
    for (const st of Object.values(map.st)) {
      const r = (st.kind === "superhub" ? 7 : st.kind === "regional" ? 4.5 : st.kind === "gateway" ? 2.8 : 2.2) * z;
      if (st.kind === "superhub") {
        const n = rampAt(st.code, clock), lim = s.hub_gates && s.hub_gates[st.code];
        const cap = lim || Math.max(...Object.values(state.data.scenarios.base.kpis.peak_aircraft_on_ground));
        ctx.strokeStyle = "rgba(255,255,255,0.12)"; ctx.lineWidth = 3 * z; ctx.beginPath(); ctx.arc(st.sx, st.sy, r + 7 * z, 0, Math.PI * 2); ctx.stroke();
        ctx.strokeStyle = lim && n >= lim ? C.fuchsia : C.cyan; ctx.shadowColor = ctx.strokeStyle; ctx.shadowBlur = 10;
        ctx.beginPath(); ctx.arc(st.sx, st.sy, r + 7 * z, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * clamp(n / cap, 0, 1)); ctx.stroke(); ctx.shadowBlur = 0;
        ctx.font = `700 ${10 * z}px "JetBrains Mono",monospace`; ctx.fillStyle = "#e9fbff";
        ctx.fillText(`${n} on ramp${lim ? ` / ${lim}` : ""}`, st.sx + r + 12 * z, st.sy + (st.code === "SDF" ? -14 : 22) * z);
      }
      ctx.fillStyle = st.kind === "superhub" ? "#fff" : st.kind === "regional" ? C.cyan : st.kind === "feeder" ? C.purple : C.blue;
      ctx.shadowColor = st.kind === "superhub" ? C.fuchsia : ctx.fillStyle; ctx.shadowBlur = st.kind === "superhub" ? 16 : 6;
      ctx.beginPath(); ctx.arc(st.sx, st.sy, r * (st.kind === "superhub" ? 1 + 0.2 * Math.sin(now / 420) : 1), 0, Math.PI * 2); ctx.fill(); ctx.shadowBlur = 0;
    }
    us.drawLabels(ctx);
    const bank = clock >= 20 * 60 || clock < 1 * 60 ? "night inbound" : clock < 3 * 60 + 15 ? "hub sort" : clock < 9 * 60 ? "dawn outbound" : clock < 17 * 60 ? "day bank" : "pre-bank";
    $("clock").innerHTML = `${hhmm(clock)}<small>${bank.toUpperCase()} · ${up} AIRBORNE · HUB LOCAL</small>`;
  }

  function onMove(ev) {
    const r = map.cv.getBoundingClientRect(), x = ev.clientX - r.left, y = ev.clientY - r.top, tip = $("tip"), d = state.data, s = scenario();
    let best = null, bd = 12;
    d.flights.forEach((f, i) => {
      if (!airborne(f, state.clock)) return;
      const [px, py] = pointAt(map.routes[`${f.origin}-${f.dest}`], elapsed(f, state.clock) / f.block);
      const dd = Math.hypot(px - x, py - y); if (dd < bd) { bd = dd; best = { type: "f", i }; }
    });
    if (!best) for (const st of Object.values(map.st)) { const dd = Math.hypot(st.sx - x, st.sy - y); if (dd < 9) best = { type: "s", st }; }
    if (!best) { tip.style.opacity = 0; return; }
    let html;
    if (best.type === "f") {
      const f = d.flights[best.i], row = s.flights[best.i], ft = row[0] >= 0 ? d.fleet[row[0]] : null;
      html = `<b>${f.id}</b> · ${f.bank} bank<br>${f.origin} ${hhmm(f.dep)} → ${f.dest} ${hhmm(f.dep + f.block)}<br>` +
        (ft ? `${ft.name} (${ft.capacity} t)` : `<span style="color:#ff3b5c">CANCELLED</span>`) +
        `<br>${row[1].toFixed(1)} t offered (${M((row[1] * 1000) / d.meta.kg_per_piece)} pieces, ${pct(f.share_1da, 0)} 1DA)` +
        (row[2] < row[1] - 0.05 ? `<br><span style="color:#ff3b5c">spills ${(row[1] - row[2]).toFixed(1)} t</span>` : "");
    } else {
      const st = best.st, apt = d.airports.find((a) => a.code === st.code);
      html = `<b>${st.code}</b> · ${st.name}<br>${st.kind}${apt && apt.rank ? ` · FAA CY2023 cargo rank #${apt.rank}` : ""}` +
        (st.kind === "superhub" ? `<br>${rampAt(st.code, state.clock)} aircraft on the ramp at ${hhmm(state.clock)}` : "");
    }
    tip.innerHTML = html; tip.style.opacity = 1;
    tip.style.left = `${Math.min(x + 14, r.width - 270)}px`; tip.style.top = `${Math.max(4, y - 10)}px`;
  }

  /* ------------------------------------------------------------------ panels */
  function buildCosts() {
    const d = state.data, mx = Math.max(...d.order.map((k) => d.scenarios[k].kpis.total_cost));
    $("costs").innerHTML = d.order.map((k) => {
      const s = d.scenarios[k], q = s.kpis;
      const w = (v) => `${(v / mx) * 100}%`;
      return `<div class="cost-row" data-view="${k}"><span class="lbl">${s.label}</span><div class="stack">` +
        `<span class="op" style="width:${w(q.operating_cost)}"></span><span class="sp" style="width:${w(q.spill_cost)}"></span><span class="cn" style="width:${w(q.cancel_cost)}"></span></div>` +
        `<span class="val">${M(q.total_cost)}</span></div>`;
    }).join("");
    document.querySelectorAll(".cost-row").forEach((el) => el.addEventListener("click", () => { stopTour(); setView(el.dataset.view); }));
  }
  function renderFleet() {
    const d = state.data, s = scenario(), mx = Math.max(...d.fleet.map((f) => f.count));
    $("fleet").innerHTML = d.fleet.map((f, i) => {
      const avail = s.fleet_available[f.name], used = s.kpis.aircraft_used[f.name] || 0, col = rgba(FLEET_RGB[i], 1);
      return `<div class="fbar"><span class="nm" style="color:${col}">${f.name}</span><div class="ftrack">` +
        `<div class="av" style="width:${(avail / mx) * 100}%"></div><div class="og" style="left:${(avail / mx) * 100}%;width:${((f.count - avail) / mx) * 100}%"></div>` +
        `<div class="us" style="width:${(used / mx) * 100}%;background:${col};box-shadow:0 0 10px ${col}"></div></div><span class="ct">${used} / ${avail}${f.count > avail ? ` <span style="color:#ff3b5c">−${f.count - avail}</span>` : ""}</span></div>`;
    }).join("");
  }
  const HG = { W: 640, H: 190, L: 30, R: 10, T: 12, B: 22 };
  function buildHub() {
    const d = state.data, s = scenario(), svg = $("hubg");
    const ymax = Math.max(10, ...Object.values(d.scenarios).flatMap((x) => Object.values(x.hub_ground).flat())) * 1.1;
    const X = (m) => HG.L + (m / DAY) * (HG.W - HG.L - HG.R), Y = (v) => HG.T + (1 - v / ymax) * (HG.H - HG.T - HG.B);
    let g = "";
    for (let h = 0; h <= 24; h += 4) g += `<line x1="${X(h * 60)}" x2="${X(h * 60)}" y1="${HG.T}" y2="${HG.H - HG.B}" stroke="rgba(140,140,200,.1)"/><text x="${X(h * 60)}" y="${HG.H - 6}" text-anchor="middle">${String(h).padStart(2, "0")}:00</text>`;
    for (let v = 0; v <= ymax; v += 10) g += `<text x="${HG.L - 5}" y="${Y(v) + 4}" text-anchor="end">${v}</text>`;
    const cols = { SDF: C.fuchsia, MEM: C.cyan };
    for (const [hub, prof] of Object.entries(s.hub_ground)) {
      const pts = prof.map((v, i) => `${X(i * d.profile_step)},${Y(v)}`).join(" ");
      g += `<polyline points="${pts}" fill="none" stroke="${cols[hub] || C.green}" stroke-width="2" style="filter:drop-shadow(0 0 4px ${cols[hub] || C.green})"/>`;
      g += `<text x="${HG.W - HG.R}" y="${HG.T + 10 + (hub === "MEM" ? 13 : 0)}" text-anchor="end" fill="${cols[hub]}">${hub} peak ${Math.max(...prof)}</text>`;
    }
    for (const [hub, lim] of Object.entries(s.hub_gates || {})) {
      g += `<line x1="${HG.L}" x2="${HG.W - HG.R}" y1="${Y(lim)}" y2="${Y(lim)}" stroke="${C.lime}" stroke-dasharray="5 4"/><text x="${X(720)}" y="${Y(lim) - 4}" text-anchor="middle" fill="${C.lime}">${hub} ramp limit ${lim}</text>`;
    }
    g += `<line id="hubCursor" y1="${HG.T}" y2="${HG.H - HG.B}" stroke="#fff" stroke-opacity=".6"/>`;
    svg.innerHTML = g;
    HG.X = X;
    $("hubSub").textContent = "from the MILP's ground-arc variables";
  }
  const AB = { data: null };
  function buildAirborne() {
    const d = state.data, s = scenario(), step = 5, n = DAY / step;
    const series = d.fleet.map(() => new Array(n).fill(0));
    d.flights.forEach((f, i) => {
      const k = s.flights[i][0]; if (k < 0) return;
      for (let m = 0; m < f.block; m += step) series[k][Math.floor(wrap(f.dep + m) / step)] += 1;
    });
    AB.data = series; AB.max = Math.max(1, ...Object.values(d.scenarios).map(() => 0), ...series[0].map((_, j) => series.reduce((a, sr) => a + sr[j], 0)));
  }
  function drawAirborne() {
    const cv = $("airborne"), r = cv.getBoundingClientRect(), dpr = Math.min(2, devicePixelRatio || 1);
    if (cv.width !== Math.round(r.width * dpr)) { cv.width = r.width * dpr; cv.height = r.height * dpr; }
    const ctx = cv.getContext("2d"); ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, r.width, r.height);
    const series = AB.data, n = series[0].length, W = r.width, H = r.height - 16;
    const base = new Array(n).fill(0), mx = AB.max * 1.08;
    series.forEach((sr, k) => {
      ctx.beginPath();
      for (let j = 0; j < n; j++) ctx.lineTo((j / (n - 1)) * W, H - ((base[j] + sr[j]) / mx) * H);
      for (let j = n - 1; j >= 0; j--) ctx.lineTo((j / (n - 1)) * W, H - (base[j] / mx) * H);
      ctx.closePath(); ctx.fillStyle = rgba(FLEET_RGB[k], 0.7); ctx.fill();
      for (let j = 0; j < n; j++) base[j] += sr[j];
    });
    ctx.fillStyle = C.muted; ctx.font = '10px "JetBrains Mono",monospace';
    for (let h = 0; h <= 24; h += 4) ctx.fillText(`${String(h).padStart(2, "0")}:00`, clamp((h / 24) * W - 14, 0, W - 34), r.height - 3);
    const cx = (wrap(state.clock) / DAY) * W;
    ctx.strokeStyle = "#fff"; ctx.globalAlpha = 0.7; ctx.beginPath(); ctx.moveTo(cx, 0); ctx.lineTo(cx, H); ctx.stroke(); ctx.globalAlpha = 1;
    const now = base[Math.floor((wrap(state.clock) / DAY) * (n - 1))];
    ctx.fillStyle = "#fff"; ctx.fillText(`${now} airborne`, clamp(cx + 5, 0, W - 80), 12);
  }

  let typeTimer = null;
  function typeExplanation() {
    const s = scenario(), out = $("expl"), k = s.kpis;
    const text = s.explanation || `- Base plan: ${state.data.flights.length} sections, total cost ${M(k.total_cost)} per day.\n` +
      `- ${M(k.piece_legs_carried)} piece-legs carried (${pct(k.demand_captured, 1)} of tons offered); Next-Day Air spilled ${M(k.piece_legs_spilled_1da)}, 2-Day Air spilled ${M(k.piece_legs_spilled_2da)}.\n` +
      `- Aircraft in use: ${Object.entries(k.aircraft_used).map(([n, v]) => `${v}× ${n}`).join(", ")}.\n` +
      `- Peak aircraft on the ramp: ${Object.entries(k.peak_aircraft_on_ground).map(([h, v]) => `${h} ${v}`).join(", ")}.\n` +
      "- Pick a scenario to see what the MILP changes and why.";
    $("explSub").textContent = `${s.label} · ${state.data.meta.explainer}`;
    clearTimeout(typeTimer);
    if (reduceMotion) { out.textContent = text; return; }
    let i = 0;
    const step = () => {
      i = Math.min(text.length, i + 4);
      out.innerHTML = `${text.slice(0, i).replace(/&/g, "&amp;").replace(/</g, "&lt;")}<span class="cursor"></span>`;
      if (i < text.length) typeTimer = setTimeout(step, 14);
    };
    step();
  }

  /* ------------------------------------------------------------------ controls */
  let tourTimer = null;
  function stopTour() { clearInterval(tourTimer); tourTimer = null; $("tour").classList.remove("on"); $("status").textContent = ""; }
  function tour(interval = Number(params.get("interval")) || 5000) {
    stopTour(); $("tour").classList.add("on");
    const seq = state.data.order; let i = 0;
    const step = () => { const k = seq[i % seq.length]; setView(k); $("status").textContent = `tour · ${scenario(k).label}`; i++; };
    step(); tourTimer = setInterval(step, interval);
  }
  function buildControls() {
    const d = state.data;
    $("scenarioButtons").innerHTML = d.order.map((k) => `<button type="button" data-view="${k}">${d.scenarios[k].label}</button>`).join("");
    document.querySelectorAll("#scenarioButtons button").forEach((b) => b.addEventListener("click", () => { stopTour(); setView(b.dataset.view); }));
    $("speed").innerHTML = [20, 40, 90].map((v) => `<button type="button" data-v="${v}" class="${v === state.speed ? "on" : ""}">${v}×</button>`).join("");
    document.querySelectorAll("#speed button").forEach((b) => b.addEventListener("click", () => {
      state.speed = Number(b.dataset.v); document.querySelectorAll("#speed button").forEach((x) => x.classList.toggle("on", x === b));
    }));
    $("pause").addEventListener("click", () => { state.paused = !state.paused; $("pause").textContent = state.paused ? "▶ Play" : "❚❚ Pause"; });
    $("tour").addEventListener("click", () => ($("tour").classList.contains("on") ? stopTour() : tour()));
    $("legend").innerHTML = d.fleet.map((f, i) => `<span class="lg-pl" style="color:${rgba(FLEET_RGB[i], 1)}">✈</span>${f.name} (${f.capacity} t)`).join(" ") +
      ` <span class="legend-sep"></span><span style="color:#ff3b5c">◯</span> spilling <span style="color:#ff3b5c">✕</span> cancelled <span class="legend-sep"></span>ring = aircraft on the ramp · lime pulse = re-fleeted vs previous view` +
      ` <span class="legend-sep"></span><span class="hint">1 minute of schedule per 1/${state.speed} s · scroll to zoom · drag to pan</span>`;
  }

  /* ------------------------------------------------------------------ boot */
  async function main() {
    startRain();
    const [data, basemap] = await Promise.all([
      fetch("data/skyforge.json", { cache: "no-cache" }).then((r) => r.json()),
      window.USMap.load("assets/geo/us-states.json"),
    ]);
    state.data = data;
    const d = data;
    $("chipSolver").textContent = `solver: ${d.meta.solver}`;
    $("chipFlights").textContent = `${d.flights.length} sections · ${Object.keys(d.routes).length} routes`;
    buildKpis(); buildControls(); buildCosts();
    map.cv = $("map"); map.ctx = map.cv.getContext("2d");
    const radius = { superhub: 16, regional: 9, gateway: 5, feeder: 4 };
    map.us = window.USMap.create(map.cv, basemap, d.airports, { onChange: () => { if (map.us) computeScreen(); }, nodeRadius: (a) => radius[a.role] ?? 2 });
    computeScreen();
    const byCode = Object.fromEntries(d.airports.map((a) => [a.code, a]));
    $("zoomSoCal").addEventListener("click", () => map.us.zoomTo(byCode.ONT.x - 4, byCode.ONT.y + 2, 3.2));
    $("zoomEast").addEventListener("click", () => map.us.zoomTo(byCode.PHL.x - 10, byCode.PHL.y + 10, 2.4));
    $("zoomReset").addEventListener("click", () => map.us.reset());
    map.cv.addEventListener("mousemove", onMove);
    map.cv.addEventListener("mouseleave", () => { $("tip").style.opacity = 0; });
    const start = d.scenarios[params.get("view")] ? params.get("view") : "base";
    state.view = start;
    setView(start);
    if (params.get("zoom") === "socal") $("zoomSoCal").click();
    if (params.get("demo") === "tour") tour();
    let last = performance.now();
    const frame = (now) => {
      const dt = Math.min(0.05, (now - last) / 1000); last = now;
      if (!state.paused && !reduceMotion) state.clock = wrap(state.clock + dt * state.speed);
      stepTransition(now);
      drawMap(now);
      drawAirborne();
      const cur = document.getElementById("hubCursor");
      if (cur && HG.X) { const x = HG.X(wrap(state.clock)); cur.setAttribute("x1", x); cur.setAttribute("x2", x); }
      requestAnimationFrame(frame);
    };
    requestAnimationFrame(frame);
    window.__skyforge = { state, map };
    window.__skyforgeReady = true;
  }
  main().catch((err) => { document.body.insertAdjacentHTML("beforeend", `<p style="color:#ff2bd6;padding:20px">Failed to load data: ${err}</p>`); console.error(err); });
})();
