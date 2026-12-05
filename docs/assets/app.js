/* SkyForge animated dashboard.
 * Reads data/skyforge.json (written by `skyforge export-web` from real MILP solves) and animates it.
 * No dependencies, no server: canvas for the map and timeline, SVG for the hub-ground curve.
 */
(() => {
  "use strict";

  const C = {
    green: "#00ff9c", blue: "#2f7bff", cyan: "#22e4ff", purple: "#a855f7",
    fuchsia: "#ff2bd6", gold: "#ffc53d", red: "#ff3b5c", ink: "#e8ecff", muted: "#8a90b2", dim: "#4b5175",
  };
  const FLEET_RGB = [[255, 43, 214], [47, 123, 255], [0, 255, 156], [168, 85, 247], [34, 228, 255]];
  const RED = [255, 59, 92];
  const DAY = 1440;
  const params = new URLSearchParams(location.search);
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const $ = (id) => document.getElementById(id);
  const lerp = (a, b, t) => a + (b - a) * t;
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
  const fmt = (v, d = 0) => v.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  const pct = (v, d = 1) => `${(v * 100).toFixed(d)}%`;
  const rgba = (rgb, a) => `rgba(${rgb[0] | 0},${rgb[1] | 0},${rgb[2] | 0},${a})`;
  const hhmm = (m) => { m = ((Math.floor(m) % DAY) + DAY) % DAY; return `${String((m / 60) | 0).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`; };
  const wrap = (m) => ((m % DAY) + DAY) % DAY;

  /* ------------------------------------------------------------------ matrix rain */
  function startRain() {
    const cv = $("rain"), ctx = cv.getContext("2d");
    const glyphs = "アイウエオカキクケコサシスセソタチツテトナニヌネノ0123456789ΣΔπ∞<>{}=+".split("");
    let cols = [], size = 16;
    const resize = () => {
      cv.width = innerWidth; cv.height = innerHeight;
      cols = Array.from({ length: Math.ceil(cv.width / size) }, () => Math.random() * -50);
    };
    resize(); addEventListener("resize", resize);
    let last = 0;
    const tick = (ts) => {
      if (ts - last > 55) {
        last = ts;
        ctx.fillStyle = "rgba(4,5,10,0.12)"; ctx.fillRect(0, 0, cv.width, cv.height);
        ctx.font = `${size - 2}px monospace`;
        cols.forEach((y, i) => {
          ctx.fillStyle = Math.random() < 0.04 ? C.fuchsia : Math.random() < 0.08 ? C.purple : C.green;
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
    data: null, view: "base", clock: 19 * 60 + 50, paused: false, speed: 1, ff: false,
    fleetIndex: {}, flightById: {},
    disp: { colors: {}, alpha: {}, kpi: {}, hub: [] }, // what is drawn now (tweened)
    from: null, to: null, trStart: 0, trDur: 1300,
  };

  function scenario(name = state.view) { return state.data.scenarios[name]; }

  function targetFor(name) {
    const s = scenario(name), k = s.kpis;
    const colors = {}, alpha = {};
    for (const f of state.data.flights) {
      const a = s.flights[f.id];
      colors[f.id] = a.fleet === "CANCELLED" ? RED : FLEET_RGB[state.fleetIndex[a.fleet]];
      alpha[f.id] = a.fleet === "CANCELLED" ? 0 : 1;
    }
    const used = Object.values(k.aircraft_used).reduce((a, b) => a + b, 0);
    const kpi = {
      total: k.total_cost, op: k.operating_cost, spill: k.spill_cost, cancel: k.cancel_cost,
      ncancel: k.cancelled_flights.length, captured: k.demand_captured,
      spilledT: k.tons_offered - k.tons_carried, used,
    };
    for (const f of state.data.fleet) kpi[`u_${f.name}`] = k.aircraft_used[f.name] ?? 0;
    return { colors, alpha, kpi, hub: s.hub_ground.slice() };
  }

  function snapshot() {
    const d = state.disp;
    return { colors: { ...d.colors }, alpha: { ...d.alpha }, kpi: { ...d.kpi }, hub: d.hub.slice() };
  }

  function setView(name, instant = false) {
    state.view = name;
    state.to = targetFor(name);
    state.from = instant || !state.disp.hub.length ? state.to : snapshot();
    state.trStart = performance.now();
    document.querySelectorAll("#scenarioButtons button").forEach((b) => b.classList.toggle("on", b.dataset.v === name));
    document.querySelectorAll(".cost-row").forEach((r) => r.classList.toggle("on", r.dataset.v === name));
    renderStatic();
    typeExplanation();
  }

  function stepTransition(now) {
    const t = ease(clamp((now - state.trStart) / state.trDur, 0, 1));
    const { from, to } = state, d = state.disp;
    for (const id in to.colors) {
      d.colors[id] = from.colors[id].map((c, i) => lerp(c, to.colors[id][i], t));
      d.alpha[id] = lerp(from.alpha[id], to.alpha[id], t);
    }
    for (const k in to.kpi) d.kpi[k] = lerp(from.kpi[k] ?? to.kpi[k], to.kpi[k], t);
    d.hub = to.hub.map((v, i) => lerp(from.hub[i] ?? v, v, t));
    d.t = t;
  }

  /* ------------------------------------------------------------------ KPIs */
  const KPIS = [
    { id: "total", k: "Total cost / day", accent: C.fuchsia, v: (k) => fmt(k.total), s: () => delta(scenario().delta_vs_base.total_cost) },
    { id: "op", k: "Operating cost", accent: C.blue, v: (k) => fmt(k.op), s: () => "block hours × cost per hour" },
    { id: "spill", k: "Spill cost", accent: C.purple, v: (k) => fmt(k.spill), s: (k) => `${fmt(k.spilledT, 1)} t not carried` },
    { id: "cancel", k: "Cancelled flights", accent: C.red, v: (k) => fmt(k.ncancel), s: (k) => `penalty ${fmt(k.cancel)}` },
    { id: "cap", k: "Demand captured", accent: C.green, v: (k) => pct(k.captured), s: () => { const s = scenario().kpis; return `${fmt(s.tons_carried, 1)} of ${fmt(s.tons_offered, 1)} t`; } },
    { id: "used", k: "Aircraft used", accent: C.cyan, v: (k) => `${Math.round(k.used)} / ${available()}`, s: () => `peak ${scenario().kpis.peak_aircraft_on_ground_at_hub} on ground at hub` },
  ];
  function delta(v) {
    if (Math.abs(v) < 0.5) return "this is the base plan";
    return `<span class="${v > 0 ? "up" : "down"}">${v > 0 ? "+" : "−"}${fmt(Math.abs(v))}</span> vs base`;
  }
  function available() { return Object.values(scenario().fleet_available).reduce((a, b) => a + b, 0); }
  function buildKpis() {
    $("kpis").innerHTML = KPIS.map((c) => `<div class="kpi" style="--accent:${c.accent}"><div class="k">${c.k}</div><div class="v" id="kv_${c.id}"></div><div class="s" id="ks_${c.id}"></div></div>`).join("");
  }
  function updateKpis() {
    const k = state.disp.kpi;
    for (const c of KPIS) {
      $(`kv_${c.id}`).textContent = c.v(k);
      $(`ks_${c.id}`).innerHTML = c.s(k);
    }
  }

  /* ------------------------------------------------------------------ map geometry */
  const map = { cv: null, ctx: null, w: 0, h: 0, dpr: 1, pos: {}, planes: [] };

  function layoutMap() {
    const cv = $("map"), r = cv.getBoundingClientRect(), dpr = Math.min(2, devicePixelRatio || 1);
    cv.width = r.width * dpr; cv.height = r.height * dpr;
    Object.assign(map, { cv, ctx: cv.getContext("2d"), w: r.width, h: r.height, dpr });
    const st = state.data.stations;
    const xs = st.map((s) => s.x), ys = st.map((s) => -s.y);
    const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
    const pad = 62, sc = Math.min((r.width - 2 * pad) / (maxX - minX), (r.height - 2 * pad - 30) / (maxY - minY));
    const ox = (r.width - (maxX - minX) * sc) / 2, oy = 30 + (r.height - 30 - (maxY - minY) * sc) / 2;
    for (const s of st) map.pos[s.code] = { x: ox + (s.x - minX) * sc, y: oy + (-s.y - minY) * sc };
  }

  // Each direction gets its own curved lane (offset to the left of travel), so in- and outbound never overlap.
  function curve(o, d) {
    const a = map.pos[o], b = map.pos[d];
    const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2, dx = b.x - a.x, dy = b.y - a.y, L = Math.hypot(dx, dy);
    return { a, b, c: { x: mx - (dy / L) * L * 0.16, y: my + (dx / L) * L * 0.16 } };
  }
  function bez(q, t) {
    const u = 1 - t;
    return {
      x: u * u * q.a.x + 2 * u * t * q.c.x + t * t * q.b.x,
      y: u * u * q.a.y + 2 * u * t * q.c.y + t * t * q.b.y,
      ang: Math.atan2(2 * u * (q.c.y - q.a.y) + 2 * t * (q.b.y - q.c.y), 2 * u * (q.c.x - q.a.x) + 2 * t * (q.b.x - q.c.x)),
    };
  }
  const elapsed = (f, clock) => wrap(clock - f.dep);
  const airborne = (f, clock) => elapsed(f, clock) < f.block;

  function drawPlane(ctx, x, y, ang, size, rgb, a) {
    ctx.save(); ctx.translate(x, y); ctx.rotate(ang); ctx.scale(size, size);
    ctx.shadowColor = rgba(rgb, 0.95 * a); ctx.shadowBlur = 16;
    ctx.fillStyle = rgba([255, 255, 255], 0.92 * a);
    ctx.beginPath();
    ctx.moveTo(9, 0); ctx.lineTo(3, -1.4); ctx.lineTo(-1, -8.5); ctx.lineTo(-3.2, -8.5); ctx.lineTo(-1.4, -1.6);
    ctx.lineTo(-6.5, -1.6); ctx.lineTo(-8.5, -4.2); ctx.lineTo(-9.6, -4.2); ctx.lineTo(-8.4, 0);
    ctx.lineTo(-9.6, 4.2); ctx.lineTo(-8.5, 4.2); ctx.lineTo(-6.5, 1.6); ctx.lineTo(-1.4, 1.6);
    ctx.lineTo(-3.2, 8.5); ctx.lineTo(-1, 8.5); ctx.lineTo(3, 1.4); ctx.closePath();
    ctx.fill();
    ctx.lineWidth = 1.3 / size; ctx.strokeStyle = rgba(rgb, a); ctx.stroke();
    ctx.restore();
  }

  function drawMap(now) {
    const { ctx, w, h, dpr } = map, d = state.data, s = scenario(), clock = state.clock;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const hub = map.pos[d.hub];
    // range rings
    ctx.strokeStyle = "rgba(47,123,255,0.07)"; ctx.lineWidth = 1;
    for (let r = 80; r < Math.max(w, h); r += 80) { ctx.beginPath(); ctx.arc(hub.x, hub.y, r, 0, Math.PI * 2); ctx.stroke(); }

    // route lanes; brightness from the demand flown on that lane in this scenario
    for (const f of d.flights) {
      const q = curve(f.origin, f.dest), a = s.flights[f.id], cancelled = a.fleet === "CANCELLED";
      ctx.beginPath(); ctx.moveTo(q.a.x, q.a.y); ctx.quadraticCurveTo(q.c.x, q.c.y, q.b.x, q.b.y);
      if (cancelled) {
        ctx.setLineDash([6, 6]); ctx.lineDashOffset = -now / 60;
        ctx.strokeStyle = rgba(RED, 0.55 + 0.25 * Math.sin(now / 250)); ctx.lineWidth = 1.6;
      } else {
        ctx.setLineDash([]);
        ctx.strokeStyle = rgba(state.disp.colors[f.id], 0.1 + 0.18 * clamp(a.carried / 90, 0, 1)); ctx.lineWidth = 1 + 2.2 * clamp(a.carried / 90, 0, 1);
      }
      ctx.stroke();
    }
    ctx.setLineDash([]);

    // spokes (+ arrival flashes)
    for (const st of d.stations) {
      if (st.hub) continue;
      const p = map.pos[st.code];
      let flash = 0;
      for (const f of d.flights) {
        if (f.dest !== st.code || s.flights[f.id].fleet === "CANCELLED") continue;
        const since = elapsed(f, clock) - f.block;
        if (since >= 0 && since < 30) flash = Math.max(flash, 1 - since / 30);
      }
      if (flash > 0) {
        ctx.beginPath(); ctx.arc(p.x, p.y, 8 + (1 - flash) * 22, 0, Math.PI * 2);
        ctx.strokeStyle = rgba([34, 228, 255], flash * 0.8); ctx.lineWidth = 2; ctx.stroke();
      }
      ctx.save(); ctx.shadowColor = C.cyan; ctx.shadowBlur = 12;
      ctx.fillStyle = "#0b1020"; ctx.strokeStyle = C.cyan; ctx.lineWidth = 2;
      ctx.beginPath(); ctx.arc(p.x, p.y, 6.5, 0, Math.PI * 2); ctx.fill(); ctx.stroke(); ctx.restore();
      ctx.fillStyle = C.ink; ctx.font = "600 11.5px JetBrains Mono, monospace"; ctx.textAlign = "center";
      ctx.fillText(st.code, p.x, p.y - 13);
    }

    // hub: gate slots lit by aircraft on the ground (from the MILP's ground variables)
    const total = d.fleet.reduce((a, f) => a + f.count, 0);
    const onGround = hubAt(clock), gates = s.hub_gates;
    const pulse = 0.5 + 0.5 * Math.sin(now / (520 - 30 * onGround));
    ctx.save(); ctx.shadowColor = C.fuchsia; ctx.shadowBlur = 24 + 14 * pulse;
    const grd = ctx.createRadialGradient(hub.x, hub.y, 2, hub.x, hub.y, 26);
    grd.addColorStop(0, "#fff"); grd.addColorStop(0.35, C.fuchsia); grd.addColorStop(1, "rgba(168,85,247,0.05)");
    ctx.fillStyle = grd; ctx.beginPath(); ctx.arc(hub.x, hub.y, 18 + 4 * pulse, 0, Math.PI * 2); ctx.fill(); ctx.restore();
    for (let i = 0; i < total; i++) {
      const a0 = -Math.PI / 2 + (i / total) * Math.PI * 2 + 0.05, a1 = a0 + (Math.PI * 2) / total - 0.1;
      const lit = clamp(onGround - i, 0, 1), over = gates != null && i >= gates;
      ctx.beginPath(); ctx.arc(hub.x, hub.y, 34, a0, a1);
      ctx.lineWidth = 6; ctx.lineCap = "round";
      ctx.strokeStyle = lit > 0 ? rgba([0, 255, 156], 0.25 + 0.75 * lit) : over ? "rgba(255,59,92,0.35)" : "rgba(255,255,255,0.08)";
      if (lit > 0) { ctx.shadowColor = C.green; ctx.shadowBlur = 12; } else ctx.shadowBlur = 0;
      ctx.stroke();
    }
    ctx.shadowBlur = 0;
    if (gates != null) {
      const ag = -Math.PI / 2 + (gates / total) * Math.PI * 2;
      ctx.strokeStyle = C.gold; ctx.lineWidth = 2.5;
      ctx.beginPath(); ctx.moveTo(hub.x + 27 * Math.cos(ag), hub.y + 27 * Math.sin(ag)); ctx.lineTo(hub.x + 44 * Math.cos(ag), hub.y + 44 * Math.sin(ag)); ctx.stroke();
    }
    ctx.fillStyle = "#fff"; ctx.font = "700 12px JetBrains Mono, monospace"; ctx.textAlign = "center";
    ctx.fillText(d.hub, hub.x, hub.y + 56);
    ctx.fillStyle = C.green; ctx.font = "600 11px JetBrains Mono, monospace";
    ctx.fillText(`${Math.round(onGround)} on ground${gates != null ? ` · limit ${gates}` : ""}`, hub.x, hub.y + 70);

    // aircraft: one per airborne flight, coloured by the fleet type the MILP assigned
    map.planes = [];
    for (const f of d.flights) {
      if (!airborne(f, clock)) continue;
      const a = s.flights[f.id], q = curve(f.origin, f.dest), p = elapsed(f, clock) / f.block;
      const rgb = state.disp.colors[f.id], al = state.disp.alpha[f.id];
      if (a.fleet === "CANCELLED" && al < 0.05) {
        const g = bez(q, p);
        ctx.strokeStyle = rgba(RED, 0.6 + 0.4 * Math.sin(now / 160)); ctx.lineWidth = 2.2;
        ctx.beginPath(); ctx.moveTo(g.x - 6, g.y - 6); ctx.lineTo(g.x + 6, g.y + 6); ctx.moveTo(g.x + 6, g.y - 6); ctx.lineTo(g.x - 6, g.y + 6); ctx.stroke();
        map.planes.push({ f, x: g.x, y: g.y });
        continue;
      }
      // trail
      for (let k = 0; k < 14; k++) {
        const t0 = p - k * 0.012;
        if (t0 < 0) break;
        const g = bez(q, t0);
        ctx.fillStyle = rgba(rgb, al * 0.5 * (1 - k / 14));
        ctx.beginPath(); ctx.arc(g.x, g.y, 2.4 * (1 - k / 14) + 0.6, 0, Math.PI * 2); ctx.fill();
      }
      const g = bez(q, p), cap = a.fleet === "CANCELLED" ? 30 : d.fleet[state.fleetIndex[a.fleet]].capacity;
      const size = 0.75 + 0.75 * Math.sqrt(cap / 90);
      if (a.carried < a.demand - 0.05) { // spill: demand above the assigned type's capacity
        ctx.strokeStyle = rgba([168, 85, 247], 0.5 + 0.4 * Math.sin(now / 200)); ctx.lineWidth = 1.5;
        ctx.beginPath(); ctx.arc(g.x, g.y, 15 * size, 0, Math.PI * 2); ctx.stroke();
      }
      drawPlane(ctx, g.x, g.y, g.ang, size, rgb, Math.max(al, 0.15));
      map.planes.push({ f, x: g.x, y: g.y });
    }
  }

  function hubAt(clock) {
    const step = state.data.profile_step, hp = state.disp.hub;
    return hp[clamp(Math.floor(wrap(clock) / step), 0, hp.length - 1)] ?? 0;
  }

  function onMove(ev) {
    const r = map.cv.getBoundingClientRect(), mx = ev.clientX - r.left, my = ev.clientY - r.top;
    const hit = map.planes.find((p) => Math.hypot(p.x - mx, p.y - my) < 16);
    const tip = $("tip");
    if (!hit) { tip.style.opacity = 0; return; }
    const f = hit.f, a = scenario().flights[f.id];
    tip.innerHTML = `<b>${f.id}</b> ${f.origin} → ${f.dest}<br>${hhmm(f.dep)} – ${hhmm(f.dep + f.block)} · ${f.block} min block<br>` +
      (a.fleet === "CANCELLED" ? `<span style="color:${C.red}">cancelled by the MILP</span> · ${fmt(a.demand, 1)} t spilled`
        : `${a.fleet} · carries ${fmt(a.carried, 1)} of ${fmt(a.demand, 1)} t${a.carried < a.demand - 0.05 ? ` · <span style="color:${C.purple}">spill ${fmt(a.demand - a.carried, 1)} t</span>` : ""}`);
    tip.style.left = `${Math.min(mx + 14, r.width - 230)}px`; tip.style.top = `${my + 12}px`; tip.style.opacity = 1;
  }

  /* ------------------------------------------------------------------ cost bars, fleet slots */
  function buildCosts() {
    const d = state.data, max = Math.max(...d.order.map((n) => d.scenarios[n].kpis.total_cost));
    $("costs").innerHTML = d.order.map((n) => {
      const k = d.scenarios[n].kpis;
      return `<div class="cost-row" data-v="${n}"><span class="lbl">${d.scenarios[n].label}</span>
        <div class="stack"><span class="op" data-w="${k.operating_cost / max}"></span><span class="sp" data-w="${k.spill_cost / max}"></span><span class="cn" data-w="${k.cancel_cost / max}"></span></div>
        <span class="val">${fmt(k.total_cost)}</span></div>`;
    }).join("");
    document.querySelectorAll(".cost-row").forEach((r) => r.addEventListener("click", () => { stopTour(); setView(r.dataset.v); }));
    requestAnimationFrame(() => setTimeout(() => document.querySelectorAll(".stack span").forEach((e) => { e.style.width = `${e.dataset.w * 100}%`; }), 120));
  }

  function renderFleet() {
    const d = state.data, s = scenario();
    $("fleet").innerHTML = d.fleet.map((f, i) => {
      const avail = s.fleet_available[f.name], used = s.kpis.aircraft_used[f.name] ?? 0, rgb = FLEET_RGB[i];
      const slots = Array.from({ length: f.count }, (_, j) => j >= avail ? `<span class="slot aog" title="aircraft on ground (unavailable)"></span>`
        : j < used ? `<span class="slot used" style="background:${rgba(rgb, 0.9)};box-shadow:0 0 10px ${rgba(rgb, 0.8)}"></span>` : `<span class="slot"></span>`).join("");
      return `<div class="fleet-row"><span class="nm" style="color:${rgba(rgb, 1)}">${f.name}</span><div class="slots">${slots}</div><span class="ct">${used}/${avail}</span></div>`;
    }).join("");
  }

  /* ------------------------------------------------------------------ hub ground curve (SVG) */
  const HG = { W: 640, H: 170, L: 30, R: 10, T: 12, B: 22 };
  let ymaxHub = 1;
  function buildHub() {
    const d = state.data, svg = $("hubg");
    ymaxHub = Math.max(...d.order.map((n) => Math.max(...d.scenarios[n].hub_ground))) + 1;
    const x = (m) => HG.L + (m / DAY) * (HG.W - HG.L - HG.R), y = (v) => HG.H - HG.B - (v / ymaxHub) * (HG.H - HG.T - HG.B);
    let g = `<defs><linearGradient id="hgfill" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="${C.green}" stop-opacity=".45"/><stop offset="1" stop-color="${C.green}" stop-opacity="0"/></linearGradient></defs>`;
    for (let v = 0; v <= ymaxHub; v += 2) g += `<line x1="${HG.L}" x2="${HG.W - HG.R}" y1="${y(v)}" y2="${y(v)}" stroke="rgba(140,140,200,.12)"/><text x="${HG.L - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`;
    for (let hr = 0; hr <= 24; hr += 3) g += `<text x="${x(hr * 60)}" y="${HG.H - 5}" text-anchor="middle">${String(hr).padStart(2, "0")}h</text>`;
    g += `<path id="hgArea" fill="url(#hgfill)"/><path id="hgLine" fill="none" stroke="${C.green}" stroke-width="2.2" style="filter:drop-shadow(0 0 5px ${C.green})"/>`;
    g += `<g id="hgGate"></g><line id="hgPlay" y1="${HG.T}" y2="${HG.H - HG.B}" stroke="${C.cyan}" stroke-width="1.5" style="filter:drop-shadow(0 0 6px ${C.cyan})"/>`;
    svg.innerHTML = g;
    Object.assign(HG, { x, y });
  }
  function drawHub() {
    const hp = state.disp.hub, step = state.data.profile_step;
    let path = "";
    hp.forEach((v, i) => { const X = HG.x(i * step), Y = HG.y(v); path += i ? `H${X.toFixed(1)}V${Y.toFixed(1)}` : `M${X.toFixed(1)},${Y.toFixed(1)}`; });
    $("hgLine").setAttribute("d", path);
    $("hgArea").setAttribute("d", `${path}V${HG.y(0)}H${HG.x(0)}Z`);
    const px = HG.x(wrap(state.clock));
    $("hgPlay").setAttribute("x1", px); $("hgPlay").setAttribute("x2", px);
  }
  function renderGate() {
    const s = scenario(), g = $("hgGate");
    g.innerHTML = s.hub_gates == null ? "" :
      `<line x1="${HG.L}" x2="${HG.W - HG.R}" y1="${HG.y(s.hub_gates)}" y2="${HG.y(s.hub_gates)}" stroke="${C.gold}" stroke-dasharray="6 5" stroke-width="1.6"/>` +
      `<text x="${HG.W - HG.R}" y="${HG.y(s.hub_gates) - 5}" text-anchor="end" style="fill:${C.gold}">gate limit ${s.hub_gates}</text>`;
    $("hubSub").textContent = `${s.label} · peak ${s.kpis.peak_aircraft_on_ground_at_hub}`;
  }

  /* ------------------------------------------------------------------ gantt (canvas) */
  const gantt = { rows: [] };
  function layoutGantt() {
    const cv = $("gantt"), d = state.data, dpr = Math.min(2, devicePixelRatio || 1);
    gantt.rows = d.flights.slice().sort((a, b) => a.id.localeCompare(b.id));
    const rowH = 13, w = cv.getBoundingClientRect().width, h = gantt.rows.length * rowH + 26;
    cv.style.height = `${h}px`; cv.width = w * dpr; cv.height = h * dpr;
    Object.assign(gantt, { cv, ctx: cv.getContext("2d"), w, h, dpr, rowH, L: 82, R: 8 });
  }
  function drawGantt(now) {
    const { ctx, w, h, dpr, rowH, L, R } = gantt, s = scenario(), base = state.data.scenarios.base;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, w, h);
    const x = (m) => L + (m / DAY) * (w - L - R);
    ctx.font = "10.5px JetBrains Mono, monospace"; ctx.textAlign = "center";
    for (let hr = 0; hr <= 24; hr += 2) {
      ctx.strokeStyle = "rgba(140,140,200,.1)"; ctx.beginPath(); ctx.moveTo(x(hr * 60), 0); ctx.lineTo(x(hr * 60), h - 18); ctx.stroke();
      ctx.fillStyle = C.muted; ctx.fillText(`${String(hr).padStart(2, "0")}h`, x(hr * 60), h - 5);
    }
    gantt.rows.forEach((f, i) => {
      const y = i * rowH + 2, a = s.flights[f.id], rgb = state.disp.colors[f.id], cancelled = a.fleet === "CANCELLED";
      const changed = base.flights[f.id].fleet !== a.fleet, live = airborne(f, state.clock);
      ctx.fillStyle = changed ? C.gold : C.muted; ctx.textAlign = "right"; ctx.fillText(f.id, L - 8, y + rowH - 3);
      const segs = f.dep + f.block > DAY ? [[f.dep, DAY], [0, f.dep + f.block - DAY]] : [[f.dep, f.dep + f.block]];
      for (const [s0, s1] of segs) {
        const bx = x(s0), bw = Math.max(2, x(s1) - x(s0));
        ctx.save();
        if (cancelled) {
          ctx.strokeStyle = rgba(RED, 0.9); ctx.setLineDash([3, 3]); ctx.lineWidth = 1.2; ctx.strokeRect(bx, y + 1, bw, rowH - 4);
        } else {
          ctx.shadowColor = rgba(rgb, 0.9); ctx.shadowBlur = live ? 14 : 4;
          ctx.fillStyle = rgba(rgb, live ? 1 : 0.72); ctx.fillRect(bx, y + 1, bw, rowH - 4);
        }
        if (changed) { ctx.setLineDash([]); ctx.shadowBlur = 0; ctx.strokeStyle = C.gold; ctx.lineWidth = 1.4; ctx.strokeRect(bx - 1, y, bw + 2, rowH - 2); }
        ctx.restore();
      }
    });
    const px = x(wrap(state.clock));
    ctx.save(); ctx.strokeStyle = C.cyan; ctx.lineWidth = 1.6; ctx.shadowColor = C.cyan; ctx.shadowBlur = 10;
    ctx.beginPath(); ctx.moveTo(px, 0); ctx.lineTo(px, h - 18); ctx.stroke(); ctx.restore();
  }

  /* ------------------------------------------------------------------ explainer */
  let typeTimer = null;
  function typeExplanation() {
    clearInterval(typeTimer);
    const s = scenario(), k = s.kpis, el = $("expl");
    const text = s.explanation ?? [
      `- Base plan: ${state.data.flights.length} flights, all flown; total cost ${fmt(k.total_cost)} per day.`,
      `- Operating ${fmt(k.operating_cost)}, spill ${fmt(k.spill_cost)}; demand captured ${pct(k.demand_captured)}.`,
      `- Aircraft tied up: ${Object.entries(k.aircraft_used).map(([n, v]) => `${v}x ${n}`).join(", ")}.`,
      `- Peak ${k.peak_aircraft_on_ground_at_hub} aircraft on the ground at the hub during the sort.`,
      "- Pick a what-if above to see what the optimizer changes and why.",
    ].join("\n");
    $("explSub").textContent = s.explanation ? "offline template from explain.py · Grok writes this when XAI_API_KEY is set" : "plan summary";
    if (reduceMotion) { el.textContent = text; return; }
    let i = 0;
    typeTimer = setInterval(() => {
      i = Math.min(text.length, i + 3);
      el.innerHTML = `${text.slice(0, i).replace(/</g, "&lt;")}<span class="cursor"></span>`;
      if (i >= text.length) clearInterval(typeTimer);
    }, 16);
  }

  /* ------------------------------------------------------------------ static bits per view */
  function renderStatic() {
    const s = scenario();
    $("mapSub").textContent = `${s.label} · 24h cyclic day · idle hours fast-forward`;
    renderFleet(); renderGate();
  }

  /* ------------------------------------------------------------------ controls */
  let tourTimer = null;
  function stopTour() { clearInterval(tourTimer); tourTimer = null; $("tour").classList.remove("on"); $("status").textContent = ""; }
  function tour(interval = 4500) {
    if (tourTimer) return stopTour();
    $("tour").classList.add("on");
    const order = state.data.order;
    let i = order.indexOf(state.view);
    const next = () => { i = (i + 1) % order.length; setView(order[i]); $("status").textContent = `tour · ${scenario().label}`; };
    $("status").textContent = `tour · ${scenario().label}`;
    tourTimer = setInterval(next, interval);
  }
  function buildControls() {
    const d = state.data;
    $("scenarioButtons").innerHTML = d.order.map((n) => `<button type="button" data-v="${n}">${d.scenarios[n].label}</button>`).join("");
    document.querySelectorAll("#scenarioButtons button").forEach((b) => b.addEventListener("click", () => { stopTour(); setView(b.dataset.v); }));
    $("speed").innerHTML = [1, 2, 4].map((v) => `<button type="button" data-s="${v}" class="${v === 1 ? "on" : ""}">${v}×</button>`).join("");
    document.querySelectorAll("#speed button").forEach((b) => b.addEventListener("click", () => {
      state.speed = +b.dataset.s; document.querySelectorAll("#speed button").forEach((x) => x.classList.toggle("on", x === b));
    }));
    $("pause").addEventListener("click", () => { state.paused = !state.paused; $("pause").textContent = state.paused ? "▶ Play" : "❚❚ Pause"; });
    $("tour").addEventListener("click", () => tour());
    $("map").addEventListener("mousemove", onMove);
    $("map").addEventListener("mouseleave", () => { $("tip").style.opacity = 0; });
    $("chipSolver").textContent = d.meta.solver;
    $("chipFlights").textContent = `${d.flights.length} flights · ${d.stations.length - 1} spokes · ${d.fleet.reduce((a, f) => a + f.count, 0)} aircraft`;
    $("legend").innerHTML = d.fleet.map((f, i) => `<span class="lg pl" style="background:${rgba(FLEET_RGB[i], 1)};box-shadow:0 0 8px ${rgba(FLEET_RGB[i], 1)}"></span>${f.name} (${f.capacity} t)`).join(" ") +
      `<span class="legend-sep"></span><span class="lg cx"></span>cancelled<span class="legend-sep"></span>purple ring = spill · hub ring = aircraft on ground`;
  }

  /* ------------------------------------------------------------------ main loop */
  // Clock speed: 45 schedule-minutes per second while anything flies within ±20 min, 7× faster otherwise.
  function advance(dt) {
    if (state.paused) return;
    const busy = state.data.flights.some((f) => { const e = wrap(state.clock - f.dep + 20); return e < f.block + 40; });
    state.ff = !busy;
    state.clock = wrap(state.clock + dt * 45 * state.speed * (busy ? 1 : 7));
  }
  let lastTs = 0;
  function frame(ts) {
    const dt = lastTs ? Math.min(0.05, (ts - lastTs) / 1000) : 0;
    lastTs = ts;
    advance(dt);
    stepTransition(ts);
    drawMap(ts); drawGantt(ts); drawHub(); updateKpis();
    $("clock").innerHTML = `${hhmm(state.clock)}<small class="${state.ff ? "ff" : ""}">${state.ff ? "⏩ fast-forward · nothing airborne" : "schedule time"}</small>`;
    requestAnimationFrame(frame);
  }

  async function main() {
    const res = await fetch("data/skyforge.json");
    state.data = await res.json();
    state.data.fleet.forEach((f, i) => { state.fleetIndex[f.name] = i; });
    if (!reduceMotion) startRain();
    buildKpis(); buildControls(); buildCosts(); buildHub();
    layoutMap(); layoutGantt();
    addEventListener("resize", () => { layoutMap(); layoutGantt(); });
    const v = params.get("scenario");
    setView(v && state.data.scenarios[v] ? v : "base", true);
    if (params.get("t")) state.clock = wrap(+params.get("t"));
    requestAnimationFrame(frame);
    if (params.get("demo") === "tour") tour(+params.get("interval") || 4500);
    setTimeout(() => { window.__skyforgeReady = true; }, 400);
  }
  main().catch((e) => { console.error(e); document.body.insertAdjacentHTML("beforeend", `<p style="color:#ff3b5c;padding:20px">Failed to load data/skyforge.json: ${e}</p>`); });
})();
