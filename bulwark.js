// Bulwark: an original battle.training Armor controller written by cikezzz-dsh.
// It precomputes weighted flow fields to the centre, advances a combined-arms
// squad onto spaced objective slots, halts for aimed fire, leads moving targets
// and sidesteps observed artillery. No external code, network or clock.

const FP = 65536;
const FULL = 4096;
const TAU = Math.PI * 2;
const DRAFT = ["mbt", "mbt", "mbt"];

let R, MAP, SIDE, WIDTH, HEIGHT, TERRAIN, SPEED, PASS;
let CENTRE = null, CENTRE_FIELD = null, SLOTS = new Map();
let ORDINAL = 0;
let TICK = 0;
let MEMORY = new Map();
let UNIT_STATE = new Map();

function centreOfTile(v) { return v * FP + FP / 2; }
function centre(v) { return (v << 16) + FP / 2; }
function angleTo(ax, ay, bx, by) { return Math.round(Math.atan2(by - ay, bx - ax) / TAU * FULL) & (FULL - 1); }
function angDiff(a, b) { let d = (b - a) & (FULL - 1); return d > FULL / 2 ? d - FULL : d; }
function clamp(v, a, b) { return v < a ? a : v > b ? b : v; }
function hypot(ax, ay) { return Math.sqrt(ax * ax + ay * ay); }
function tileIndex(x, y) { return (x >> 16) + (y >> 16) * WIDTH; }
function tileOf(v) { return v >> 16; }
function passable(x, y) {
  const tx = x >> 16, ty = y >> 16;
  if (tx < 0 || ty < 0 || tx >= WIDTH || ty >= HEIGHT) return false;
  return PASS[ty * WIDTH + tx] === 1;
}
function straightClear(ax, ay, bx, by) {
  const dx = bx - ax, dy = by - ay;
  const n = Math.max(1, Math.ceil(hypot(dx, dy) / (FP * 0.55)));
  for (let i = 0; i <= n; i++) {
    const t = i / n;
    if (!passable(ax + dx * t, ay + dy * t)) return false;
  }
  return true;
}

// Weighted single-source field to one target tile.  The edge cost is the
// reciprocal of the terrain speed factor, so roads are preferred and woods
// are entered only when they shorten the route enough to pay for themselves.
function buildField(target) {
  const n = WIDTH * HEIGHT;
  const dist = new Float64Array(n);
  dist.fill(1e20);
  // A node can be improved from more than one neighbour before it is popped,
  // so the decrease-key heap needs room for several entries per grid cell.
  const hi = new Int32Array(n * 5 + 16), hd = new Float64Array(n * 5 + 16);
  let size = 0;
  function push(i, d) {
    let k = ++size;
    while (k > 1) {
      const p = k >> 1;
      if (hd[p] <= d) break;
      hi[k] = hi[p]; hd[k] = hd[p]; k = p;
    }
    hi[k] = i; hd[k] = d;
  }
  function pop() {
    const top = hi[1];
    const li = hi[size], ld = hd[size--];
    let k = 1;
    while ((k << 1) <= size) {
      let c = k << 1;
      if (c + 1 <= size && hd[c + 1] < hd[c]) c++;
      if (ld <= hd[c]) break;
      hi[k] = hi[c]; hd[k] = hd[c]; k = c;
    }
    hi[k] = li; hd[k] = ld;
    return top;
  }
  dist[target] = 0; push(target, 0);
  while (size > 0) {
    const cur = pop();
    const d = dist[cur];
    const x = cur % WIDTH, y = (cur - x) / WIDTH;
    if (x > 0) { const j = cur - 1; if (PASS[j]) { const nd = d + 65536 / SPEED[TERRAIN[j]]; if (nd < dist[j]) { dist[j] = nd; push(j, nd); } } }
    if (x + 1 < WIDTH) { const j = cur + 1; if (PASS[j]) { const nd = d + 65536 / SPEED[TERRAIN[j]]; if (nd < dist[j]) { dist[j] = nd; push(j, nd); } } }
    if (y > 0) { const j = cur - WIDTH; if (PASS[j]) { const nd = d + 65536 / SPEED[TERRAIN[j]]; if (nd < dist[j]) { dist[j] = nd; push(j, nd); } } }
    if (y + 1 < HEIGHT) { const j = cur + WIDTH; if (PASS[j]) { const nd = d + 65536 / SPEED[TERRAIN[j]]; if (nd < dist[j]) { dist[j] = nd; push(j, nd); } } }
  }
  return dist;
}

function nearestPassableTile(tx, ty) {
  for (let r = 0; r < 8; r++) {
    for (let dy = -r; dy <= r; dy++) for (let dx = -r; dx <= r; dx++) {
      if (Math.max(Math.abs(dx), Math.abs(dy)) !== r) continue;
      const x = tx + dx, y = ty + dy;
      if (x < 0 || y < 0 || x >= WIDTH || y >= HEIGHT) continue;
      if (PASS[y * WIDTH + x]) return y * WIDTH + x;
    }
  }
  return ty * WIDTH + tx;
}

function chooseSlots(h) {
  SLOTS.clear();
  const spawn = h.map.spawns[h.side];
  const sx = centreOfTile(spawn[0]), sy = centreOfTile(spawn[1]);
  let dx = CENTRE.x - sx, dy = CENTRE.y - sy;
  const dl = Math.max(1, hypot(dx, dy));
  dx /= dl; dy /= dl;
  const px = -dy, py = dx;
  const counts = {}, seen = {};
  for (const u of h.units) counts[u.kind] = (counts[u.kind] || 0) + 1;
  const usable = h.units.map((u) => {
    const idx = seen[u.kind] = (seen[u.kind] === undefined ? 0 : seen[u.kind] + 1);
    const centred = idx - (counts[u.kind] - 1) / 2;
    let fwd = 0.8, lat = centred * 2.2;
    if (u.kind === "mbt") { fwd = -1.9; lat = centred * 2.5; }
    else if (u.kind === "apc") { fwd = -0.2; lat = centred * 2.3; }
    else if (u.kind === "scout") { fwd = 1.3; lat = centred * 2.2; }
    else if (u.kind === "engineer") { fwd = -0.8; lat = centred * 2.1; }
    else if (u.kind === "artillery") { fwd = -3.1; lat = centred * 2.2; }
    else if (u.kind === "missile") { fwd = -2.8; lat = centred * 2.2; }
    else if (u.kind === "drone") { fwd = 1.9; lat = centred * 2.0; }
    return { id: u.id, px, py, fwd, lat };
  });
  const tries = [1, 0.72, 0.45, 0, 0.72, 0.45];
  const signs = [1, -1];
  for (const q of usable) {
    let found = null;
    const variants = [[q.fwd, q.lat]];
    for (const s of signs) for (const k of [1, 0.8, 0.55, 0.3, 0]) {
      if (k === 1 && s === 1) continue;
      variants.push([q.fwd, q.lat * s * k]);
    }
    for (const [fwd, lat] of variants) {
      const x = Math.round(CENTRE.x + (dx * fwd + q.px * lat) * FP);
      const y = Math.round(CENTRE.y + (dy * fwd + q.py * lat) * FP);
      if (passable(x, y) && hypot(x - CENTRE.x, y - CENTRE.y) < CENTRE.radius - 0.6 * FP) { found = [x, y]; break; }
    }
    SLOTS.set(q.id, found || [CENTRE.x, CENTRE.y]);
  }
}

function getUS(id) {
  let s = UNIT_STATE.get(id);
  if (!s) { s = { backUntil: -1, backSteer: FP, nextBack: FP, lastProgressTick: 0, lx: -1, ly: -1, lx2: 0, ly2: 0, fires: 0 }; UNIT_STATE.set(id, s); }
  return s;
}

function dodgeTarget(u, o, spec) {
  let best = null;
  for (const inc of o.incoming || []) {
    if (inc.ticks <= 0 || inc.ticks > 30) continue;
    const dx = u.x - inc.x, dy = u.y - inc.y;
    const d = hypot(dx, dy) / FP;
    const safeR = 3.25;
    if (d >= safeR) continue;
    const nx = d > 0.05 ? dx / (d * FP) : Math.cos((o.tick & 1) ? Math.PI / 2 : 0);
    const ny = d > 0.05 ? dy / (d * FP) : Math.sin((o.tick & 1) ? Math.PI / 2 : 0);
    const x = Math.round(inc.x + nx * safeR * FP), y = Math.round(inc.y + ny * safeR * FP);
    if (passable(x, y)) best = [x, y];
    else {
      for (let k = 1; k <= 5; k++) {
        const a = (o.tick * 37 + k * 683) & (FULL - 1);
        const ex = Math.round(inc.x + Math.cos(a / FULL * TAU) * safeR * FP);
        const ey = Math.round(inc.y + Math.sin(a / FULL * TAU) * safeR * FP);
        if (passable(ex, ey)) { best = [ex, ey]; break; }
      }
    }
  }
  return best;
}

function targetScore(c, cx, cy) {
  const u = R.units[c.kind] || {};
  const hp = Math.max(15, (c.hpFrac / 65536) * (u.hp || 80));
  const threat = c.kind === "missile" ? 1.7 : c.kind === "artillery" ? 1.55 : c.kind === "mbt" ? 1.25 : c.kind === "apc" ? 0.95 : c.kind === "scout" ? 0.82 : c.kind === "engineer" ? 0.66 : 0.5;
  const distance = hypot(c.x - cx, c.y - cy) / FP;
  return threat / hp * (1 + 0.35 / (1 + distance / 18));
}

function leadPoint(u, spec, c) {
  const dx = c.x - u.x, dy = c.y - u.y;
  const d = hypot(dx, dy);
  const flight = d / Math.max(1, spec.gun.shellSpeed);
  const rad = c.heading / FULL * TAU;
  let ox = Math.cos(rad) * c.speed * flight;
  let oy = Math.sin(rad) * c.speed * flight;
  const maxLead = 3.5 * FP;
  const ol = hypot(ox, oy);
  if (ol > maxLead) { ox *= maxLead / ol; oy *= maxLead / ol; }
  return [Math.round(c.x + ox), Math.round(c.y + oy)];
}

function friendlyBlocked(u, tx, ty, units) {
  if (!R.friendlyFire) return false;
  const dx = tx - u.x, dy = ty - u.y;
  const l2 = dx * dx + dy * dy;
  if (l2 < 1) return false;
  for (const f of units) {
    if (!f.alive || f.id === u.id) continue;
    const uf = R.units[f.kind];
    if (!uf || f.kind === "drone") continue;
    const t = ((f.x - u.x) * dx + (f.y - u.y) * dy) / l2;
    if (t <= 0.015 || t >= 1.06) continue;
    const qx = u.x + dx * t, qy = u.y + dy * t;
    if (hypot(f.x - qx, f.y - qy) < (uf.radius + 0.62 * FP)) return true;
  }
  return false;
}

function aimAndFire(u, spec, targets, units, o, order) {
  if (!targets.length) return;
  let target = null;
  for (const c of targets) {
    const d = hypot(c.x - u.x, c.y - u.y);
    if (spec.gun.mode === "direct" && d <= spec.gun.maxRange * 0.97 && d >= spec.gun.minRange) { target = c; break; }
  }
  if (!target) target = targets[0];
  const dist = hypot(target.x - u.x, target.y - u.y);
  const lead = leadPoint(u, spec, target);
  if (spec.gun.mode === "direct") {
    order.aimAt = lead;
    const off = Math.abs(angDiff(u.turret, angleTo(u.x, u.y, lead[0], lead[1])));
    if (u.reload === 0 && (u.ammo === -1 || u.ammo > 0) && dist <= spec.gun.maxRange * 0.97 && dist >= spec.gun.minRange &&
        off <= spec.gun.aimTolerance && !friendlyBlocked(u, lead[0], lead[1], units)) {
      order.fire = true;
    }
  } else if (spec.gun.mode === "none") {
    if (spec.secondary && u.reload2 === 0 && dist <= spec.secondary.maxRange * 0.95) {
      const off = Math.abs(angDiff(u.heading, angleTo(u.x, u.y, lead[0], lead[1])));
      if (off <= spec.secondary.aimTolerance && !friendlyBlocked(u, lead[0], lead[1], units)) order.fire = true;
      else order.steer = clamp(Math.round(angDiff(u.heading, angleTo(u.x, u.y, lead[0], lead[1])) * FP / Math.max(1, spec.turnRate)), -FP, FP);
    }
  } else if (spec.gun.mode === "indirect") {
    if (u.reload === 0 && (u.ammo === -1 || u.ammo > 0) && dist >= spec.gun.minRange && dist <= spec.gun.maxRange * 0.95) order.fire = lead;
  }
}

function driveToward(u, spec, tx, ty, o, speedCap) {
  let want = angleTo(u.x, u.y, tx, ty);
  // Small fan-out for local obstacles; the flow field has already chosen the
  // route at tile resolution, this only clears corners and hull edges.
  const probes = [0, 256, -256, 512, -512, 768, -768, 1024, -1024, 1365, -1365, 1707, -1707];
  let chosen = want;
  for (const off of probes) {
    const a = (want + off) & (FULL - 1);
    const dx = Math.cos(a / FULL * TAU), dy = Math.sin(a / FULL * TAU);
    let ok = true;
    for (const ahead of [0.85 * FP, 1.5 * FP]) {
      if (!passable(u.x + dx * ahead, u.y + dy * ahead)) { ok = false; break; }
    }
    if (ok) { chosen = a; break; }
  }
  const diff = angDiff(u.heading, chosen);
  const ad = Math.abs(diff);
  const steer = clamp(Math.round(diff * FP / Math.max(1, spec.turnRate)), -FP, FP);
  let throttle = ad > 700 ? FP * 0.1 : ad > 400 ? FP * 0.35 : ad > 180 ? FP * 0.65 : FP;
  throttle = Math.round(throttle * speedCap);
  const st = getUS(u.id);
  const tick = o.tick;
  if (st.backUntil > tick) {
    return { steer: st.backSteer, throttle: -Math.round(FP * 0.62) };
  }
  if ((u.blocked || (Math.abs(u.speed) < spec.maxSpeed * 0.07 && tick - st.lastProgressTick > 32 && tick > 55)) && tick > st.backUntil + 8) {
    st.backUntil = tick + 13;
    st.nextBack = -st.nextBack;
    st.backSteer = st.nextBack;
    st.lastProgressTick = tick;
    return { steer: st.backSteer, throttle: -Math.round(FP * 0.62) };
  }
  if (tick - st.lastProgressTick > 24) {
    const d = hypot(u.x - st.lx, u.y - st.ly) / FP;
    if (st.lx < 0 || d > 0.45) { st.lx = u.x; st.ly = u.y; st.lastProgressTick = tick; }
    else if (tick - st.lastProgressTick > 45 && tick - st.lastProgressTick > 45) { /* next tick triggers backoff */ }
  }
  return { steer, throttle };
}

function chooseGoalPoint(u, field, slot) {
  const dxs = slot[0] - u.x, dys = slot[1] - u.y;
  const ds = hypot(dxs, dys);
  if (ds < 0.48 * FP) return null;
  // Close to the objective, use the assigned slot so four hulls do not pile up.
  if (CENTRE && hypot(u.x - CENTRE.x, u.y - CENTRE.y) < CENTRE.radius * 0.86) return slot;
  let idx = tileIndex(u.x, u.y);
  if (idx < 0 || idx >= field.length || field[idx] > 1e19) return slot;
  let cur = idx;
  let bestPt = [centreOfTile(cur % WIDTH), centreOfTile(Math.floor(cur / WIDTH))];
  for (let step = 0; step < 5; step++) {
    const x = cur % WIDTH, y = (cur - x) / WIDTH;
    let next = -1, bd = field[cur];
    if (x > 0 && PASS[cur - 1] && field[cur - 1] < bd - 1e-6) { bd = field[cur - 1]; next = cur - 1; }
    if (x + 1 < WIDTH && PASS[cur + 1] && field[cur + 1] < bd - 1e-6) { bd = field[cur + 1]; next = cur + 1; }
    if (y > 0 && PASS[cur - WIDTH] && field[cur - WIDTH] < bd - 1e-6) { bd = field[cur - WIDTH]; next = cur - WIDTH; }
    if (y + 1 < HEIGHT && PASS[cur + WIDTH] && field[cur + WIDTH] < bd - 1e-6) { bd = field[cur + WIDTH]; next = cur + WIDTH; }
    if (next < 0) break;
    cur = next;
    const nx = cur % WIDTH, ny = (cur - nx) / WIDTH;
    const px = centreOfTile(nx), py = centreOfTile(ny);
    if (step === 0 || straightClear(u.x, u.y, px, py)) bestPt = [px, py];
    else break;
  }
  return bestPt;
}

globalThis.controller = {
  draft(h) {
    const d = h.draft;
    if (!d) return undefined;
    const pick = DRAFT.filter(k => d.roster.includes(k));
    const cost = pick.reduce((s, k) => s + (d.costs[k] || 99), 0);
    if (pick.length >= d.min && pick.length <= d.max && cost <= d.budget) return pick;
    return undefined;
  },

  hello(h) {
    R = h.rules; MAP = h.map; SIDE = h.side; WIDTH = MAP.width; HEIGHT = MAP.height; TERRAIN = MAP.terrain; SPEED = R.terrainSpeed; PASS = new Uint8Array(WIDTH * HEIGHT);
    for (let i = 0; i < PASS.length; i++) PASS[i] = (SPEED[TERRAIN[i]] || 0) > 0 ? 1 : 0;
    // The centre is the always-present, highest-weight objective at map centre.
    let best = null, bs = -1;
    for (const q of h.objectives || []) {
      const s = q.weight + (q.x === WIDTH * FP / 2 && q.y === HEIGHT * FP / 2 ? 100 : 0);
      if (s > bs) { bs = s; best = q; }
    }
    CENTRE = best || { x: WIDTH * FP / 2, y: HEIGHT * FP / 2, radius: 5 * FP, weight: 1 };
    const ct = nearestPassableTile(tileOf(CENTRE.x), tileOf(CENTRE.y));
    CENTRE_FIELD = buildField(ct);
    MEMORY = new Map(); UNIT_STATE = new Map(); TICK = 0;
    chooseSlots(h);
    // Pre-seed stuck tracking from the starting positions.
    for (const u of h.units) { const s = getUS(u.id); s.lx = u.x; s.ly = u.y; s.lastProgressTick = 0; }
  },

  tick(o) {
    TICK = o.tick;
    const units = o.units;
    const sz = [];
    let cx = 0, cy = 0, aliveCount = 0;
    for (const u of units) if (u.alive) { cx += u.x; cy += u.y; aliveCount++; }
    if (aliveCount) { cx /= aliveCount; cy /= aliveCount; }
    // Merge live contacts into a short-lived memory (used for pre-aiming only).
    for (const c of o.contacts) MEMORY.set(c.id, { c, tick: o.tick });
    for (const [id, m] of MEMORY) if (o.tick - m.tick > 45) MEMORY.delete(id);
    const live = o.contacts.slice().sort((a, b) => targetScore(b, cx, cy) - targetScore(a, cx, cy));
    const seenRecent = [];
    for (const m of MEMORY.values()) if (o.tick - m.tick <= 20) seenRecent.push(m.c);
    seenRecent.sort((a, b) => targetScore(b, cx, cy) - targetScore(a, cx, cy));
    const orders = [];
    for (let i = 0; i < units.length; i++) {
      const u = units[i];
      if (!u.alive) continue;
      const spec = R.units[u.kind];
      const order = { id: u.id };
      let dodge = dodgeTarget(u, o, spec);
      let target = null;
      let ti = -1;
      for (let j = 0; j < live.length; j++) {
        const c = live[j];
        if (spec.gun.mode === "direct") {
          const d = hypot(c.x - u.x, c.y - u.y);
          if (d <= spec.gun.maxRange * 0.97 && d >= spec.gun.minRange) { target = c; ti = j; break; }
        } else if (spec.gun.mode === "indirect") {
          const d = hypot(c.x - u.x, c.y - u.y);
          if (d <= spec.gun.maxRange * 0.95 && d >= spec.gun.minRange) { target = c; ti = j; break; }
        }
      }
      if (!target && seenRecent.length) target = seenRecent[0];
      if (!live.length && !target) target = null;
      const targets = target ? [target, ...live.filter(c => c !== target)] : [];

      let goal = chooseGoalPoint(u, CENTRE_FIELD, SLOTS.get(u.id) || [CENTRE.x, CENTRE.y]);
      let wantMove = !!goal;
      let stopForShot = false;
      if (o.canMove && !dodge) {
        if (target) {
          const dist = hypot(target.x - u.x, target.y - u.y);
          const inRange = dist <= spec.gun.maxRange * 0.97 && dist >= spec.gun.minRange;
          const slot = SLOTS.get(u.id) || [CENTRE.x, CENTRE.y];
          const near = hypot(u.x - slot[0], u.y - slot[1]) < 2.4 * FP;
          // Only halt for a long-range duel once close to the objective slot
          // or inside a genuinely close engagement range.  Stopping at 30
          // tiles behind a ridge both blocked our own lanes and wasted shells
          // on crests; keep rolling toward the centre instead.
          const engageRange = spec.gun.mode === "direct" ? spec.gun.maxRange * 0.45 : 0;
          if (inRange) {
            if (near || dist <= engageRange) stopForShot = true;
          } else if (near) {
            stopForShot = true;
          }
        } else if (!wantMove || goal === SLOTS.get(u.id)) {
          // At a slot with no live contact, remain in the objective.
          const slot = SLOTS.get(u.id) || [CENTRE.x, CENTRE.y];
          if (hypot(u.x - slot[0], u.y - slot[1]) < 0.6 * FP) stopForShot = true;
        }
      }
      if (!o.canMove) { wantMove = false; stopForShot = false; }
      if (dodge && o.canMove) {
        wantMove = true; goal = dodge; stopForShot = false;
        const st = getUS(u.id); st.backUntil = -1;
      }
      if (wantMove && !stopForShot && o.canMove && goal) {
        const cap = 1;
        const mv = driveToward(u, spec, goal[0], goal[1], o, cap);
        order.throttle = mv.throttle; order.steer = mv.steer;
        // record progress reference
        const st = getUS(u.id);
        if (st.lx < 0) { st.lx = u.x; st.ly = u.y; st.lastProgressTick = o.tick; }
      } else {
        // During the 2 s deployment window the engine refuses *any* move
        // order, including a zero throttle, so omit those parts entirely.
        if (o.canMove) { order.throttle = 0; order.steer = 0; }
      }

      // Weapons: the first live contact is the squad's priority; use it when
      // it is in this hull's range, otherwise use another visible hull.
      let fireTarget = null;
      for (const c of targets) {
        const d = hypot(c.x - u.x, c.y - u.y);
        if (spec.gun.mode === "direct" && d <= spec.gun.maxRange * 0.97 && d >= spec.gun.minRange) { fireTarget = c; break; }
        if (spec.gun.mode === "indirect" && d <= spec.gun.maxRange * 0.95 && d >= spec.gun.minRange) { fireTarget = c; break; }
        if (spec.gun.mode === "none" && spec.secondary && d <= spec.secondary.maxRange * 0.95) { fireTarget = c; break; }
      }
      if (fireTarget) aimAndFire(u, spec, [fireTarget, ...targets.filter(c => c !== fireTarget)], units, o, order);
      else if (target && spec.gun.mode === "direct") {
        // Pre-aim at the last known point while closing the distance.
        const lead = leadPoint(u, spec, target);
        order.aimAt = lead;
      } else if (target && (spec.gun.mode === "none" || spec.gun.mode === "indirect")) {
        // Keep secondary guns pointed roughly at the remembered contact.
        if (spec.secondary) order.steer = clamp(Math.round(angDiff(u.heading, angleTo(u.x, u.y, target.x, target.y)) * FP / Math.max(1, spec.turnRate)), -FP, FP);
      }

      // Some target may only be in memory; do not waste shells on stale data.
      if (order.fire !== undefined && !live.some(c => c.id === target.id)) delete order.fire;
      orders.push(order);
    }
    return { units: orders };
  },
};
