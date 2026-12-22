// Bulwark-Gemini: candidate optimization of Bulwark for battle.training s3.
// Key upgrades over bulwark.js v2:
// 1. Front-armor angling while reloading (MBT armor 20/10/4) + steady-hull shots (0 moveDispersion).
// 2. Anti-air filter (never waste MBT shells on drones) & fireTarget live-check bugfix.
// 3. Ballistic LOS check (buildings, ruins, deep forest, ridge crests) to save ammo & avoid stalling behind cover.
// 4. Focus-fire with overkill prevention so 3 MBTs do not waste salvos on one low-HP scout.
// 5. Flank objective capture before centreOpensAt (tick 500) and tie-breaker flank push when behind.
// 6. Wider 3-MBT firing line spacing to reduce friendlyFire lane blocking and wreckSmoke blindspots.

const FP = 65536;
const FULL = 4096;
const TAU = Math.PI * 2;
const DRAFT = ["mbt", "mbt", "mbt"];

let R, MAP, SIDE, WIDTH, HEIGHT, TERRAIN, HEIGHTS, SPEED, PASS, HSCALE;
let CENTRE = null, CENTRE_FIELD = null;
let FLANK_ALLY = null, FLANK_ALLY_FIELD = null;
let FLANK_ENEMY = null, FLANK_ENEMY_FIELD = null;
let SLOTS = new Map();
let TICK = 0;
let MEMORY = new Map();
let UNIT_STATE = new Map();

function centreOfTile(v) { return v * FP + FP / 2; }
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

// Lightweight ballistic LOS check for direct-fire shells (s3 exactBallistics).
// Rejects shots blocked by buildings (8), ruins (6), >=4 forest tiles (1), or ridges.
function shotClear(u, spec, tx, ty) {
  const dx = tx - u.x, dy = ty - u.y;
  const dist = hypot(dx, dy);
  if (dist < FP * 0.5) return true;
  const steps = Math.max(2, Math.ceil(dist / (FP * 0.8)));
  const ux = u.x >> 16, uy = u.y >> 16;
  const ex = clamp(tx >> 16, 0, WIDTH - 1), ey = clamp(ty >> 16, 0, HEIGHT - 1);
  if (ux < 0 || uy < 0 || ux >= WIDTH || uy >= HEIGHT) return false;
  const eye = (spec.eyeHeight || 5);
  const h0 = HEIGHTS[uy * WIDTH + ux] + eye;
  const h1 = HEIGHTS[ey * WIDTH + ex] + 2;
  let forestCount = 0;
  let lastIdx = uy * WIDTH + ux;
  const maxForest = (R.forestStopsShellsAfter || 4);
  for (let i = 1; i < steps; i++) {
    const t = i / steps;
    const px = (u.x + dx * t) >> 16;
    const py = (u.y + dy * t) >> 16;
    if (px < 0 || py < 0 || px >= WIDTH || py >= HEIGHT) return false;
    const idx = py * WIDTH + px;
    if (idx === lastIdx) continue;
    lastIdx = idx;
    const ter = TERRAIN[idx];
    if (ter === 8 || ter === 6) return false;
    if (ter === 1) {
      forestCount++;
      if (forestCount >= maxForest) return false;
    }
    const lineH = h0 + (h1 - h0) * t;
    if (HEIGHTS[idx] > lineH + 1.5) return false;
  }
  return true;
}

function buildField(target) {
  const n = WIDTH * HEIGHT;
  const dist = new Float64Array(n);
  dist.fill(1e20);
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
    let fwd = 0.8, lat = centred * 2.5;
    // Wider lateral spacing for 3 MBTs reduces friendlyFire blocking & splash overlap.
    if (u.kind === "mbt") { fwd = -1.6; lat = centred * 3.3; }
    else if (u.kind === "apc") { fwd = -0.2; lat = centred * 2.5; }
    else if (u.kind === "scout") { fwd = 1.3; lat = centred * 2.2; }
    else if (u.kind === "engineer") { fwd = -0.8; lat = centred * 2.1; }
    else if (u.kind === "artillery") { fwd = -3.1; lat = centred * 2.2; }
    else if (u.kind === "missile") { fwd = -2.8; lat = centred * 2.2; }
    else if (u.kind === "drone") { fwd = 1.9; lat = centred * 2.0; }
    return { id: u.id, px, py, fwd, lat };
  });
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
      if (passable(x, y) && hypot(x - CENTRE.x, y - CENTRE.y) < CENTRE.radius - 0.55 * FP) { found = [x, y]; break; }
    }
    SLOTS.set(q.id, found || [CENTRE.x, CENTRE.y]);
  }
}

function getUS(id) {
  let s = UNIT_STATE.get(id);
  if (!s) {
    s = { backUntil: -1, backSteer: FP, nextBack: FP, lastProgressTick: 0, lx: -1, ly: -1 };
    UNIT_STATE.set(id, s);
  }
  return s;
}

function dodgeTarget(u, o) {
  let best = null;
  for (const inc of o.incoming || []) {
    if (inc.ticks <= 0 || inc.ticks > 30) continue;
    const dx = u.x - inc.x, dy = u.y - inc.y;
    const d = hypot(dx, dy) / FP;
    const safeR = 3.35;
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

function estHp(c) {
  const u = R.units[c.kind] || {};
  return Math.max(12, (c.hpFrac / 65536) * (u.hp || 80));
}

function targetScore(c, cx, cy, assignedDmg) {
  const hp = Math.max(10, estHp(c) - (assignedDmg.get(c.id) || 0));
  // Prioritize heavy threats (MBT, missile, artillery) over low-DPS scouts.
  const threat =
    c.kind === "missile" ? 2.1 :
    c.kind === "artillery" ? 1.85 :
    c.kind === "mbt" ? 1.8 :
    c.kind === "apc" ? 1.05 :
    c.kind === "engineer" ? 0.85 :
    c.kind === "scout" ? 0.58 : 0.4;
  const distance = hypot(c.x - cx, c.y - cy) / FP;
  // Penalize targets already covered by lethal damage from teammates this tick.
  const overkillPen = (assignedDmg.get(c.id) || 0) >= estHp(c) ? 0.12 : 1.0;
  return overkillPen * (threat / Math.pow(hp, 0.72)) * (1 + 0.4 / (1 + distance / 18));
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
    if (hypot(f.x - qx, f.y - qy) < (uf.radius + 0.58 * FP)) return true;
  }
  return false;
}

function canHitKind(spec, c) {
  if (c.kind === "drone") {
    if (spec.gun.mode === "direct") return !!spec.gun.antiAir;
    if (spec.gun.mode === "none" && spec.secondary) return !!spec.secondary.antiAir;
    return false;
  }
  return true;
}

function driveToward(u, spec, tx, ty, o, speedCap) {
  let want = angleTo(u.x, u.y, tx, ty);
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
  }
  return { steer, throttle };
}

function chooseGoalPoint(u, field, slot, obj) {
  const dxs = slot[0] - u.x, dys = slot[1] - u.y;
  const ds = hypot(dxs, dys);
  if (ds < 0.48 * FP) return null;
  if (obj && hypot(u.x - obj.x, u.y - obj.y) < obj.radius * 0.86) return slot;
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
    R = h.rules; MAP = h.map; SIDE = h.side; WIDTH = MAP.width; HEIGHT = MAP.height;
    TERRAIN = MAP.terrain; HEIGHTS = MAP.heights; SPEED = R.terrainSpeed; HSCALE = R.heightScale || 3277;
    PASS = new Uint8Array(WIDTH * HEIGHT);
    for (let i = 0; i < PASS.length; i++) PASS[i] = (SPEED[TERRAIN[i]] || 0) > 0 ? 1 : 0;

    const objs = h.objectives || [];
    let best = null, bs = -1;
    for (let idx = 0; idx < objs.length; idx++) {
      const q = objs[idx];
      const isCenter = Math.abs(q.x - WIDTH * FP / 2) < 2 * FP && Math.abs(q.y - HEIGHT * FP / 2) < 2 * FP;
      const s = q.weight + (isCenter ? 100 : 0);
      if (s > bs) { bs = s; best = { ...q, idx }; }
    }
    CENTRE = best || { x: WIDTH * FP / 2, y: HEIGHT * FP / 2, radius: 5 * FP, weight: 1, idx: 0 };
    CENTRE_FIELD = buildField(nearestPassableTile(tileOf(CENTRE.x), tileOf(CENTRE.y)));

    // Identify ally and enemy flank objectives (active from tick 0 even before centreOpensAt).
    FLANK_ALLY = null; FLANK_ALLY_FIELD = null;
    FLANK_ENEMY = null; FLANK_ENEMY_FIELD = null;
    const spawn = h.map.spawns[h.side];
    const sx = centreOfTile(spawn[0]), sy = centreOfTile(spawn[1]);
    let bestAllyD = 1e20, bestEnemyD = -1;
    for (let idx = 0; idx < objs.length; idx++) {
      if (CENTRE && idx === CENTRE.idx) continue;
      const q = objs[idx];
      const d = hypot(q.x - sx, q.y - sy);
      if (d < bestAllyD) { bestAllyD = d; FLANK_ALLY = { ...q, idx }; }
      if (d > bestEnemyD) { bestEnemyD = d; FLANK_ENEMY = { ...q, idx }; }
    }
    if (FLANK_ALLY) {
      FLANK_ALLY_FIELD = buildField(nearestPassableTile(tileOf(FLANK_ALLY.x), tileOf(FLANK_ALLY.y)));
    }
    if (FLANK_ENEMY && (!FLANK_ALLY || FLANK_ENEMY.idx !== FLANK_ALLY.idx)) {
      FLANK_ENEMY_FIELD = buildField(nearestPassableTile(tileOf(FLANK_ENEMY.x), tileOf(FLANK_ENEMY.y)));
    }

    MEMORY = new Map(); UNIT_STATE = new Map(); TICK = 0;
    chooseSlots(h);
    for (const u of h.units) { const s = getUS(u.id); s.lx = u.x; s.ly = u.y; s.lastProgressTick = 0; }
  },

  tick(o) {
    TICK = o.tick;
    const units = o.units;
    let cx = 0, cy = 0, aliveCount = 0;
    for (const u of units) if (u.alive) { cx += u.x; cy += u.y; aliveCount++; }
    if (aliveCount) { cx /= aliveCount; cy /= aliveCount; }

    for (const c of o.contacts) MEMORY.set(c.id, { c, tick: o.tick });
    for (const [id, m] of MEMORY) if (o.tick - m.tick > 45) MEMORY.delete(id);

    const liveSet = new Set();
    for (const c of o.contacts) liveSet.add(c.id);

    const seenRecent = [];
    for (const m of MEMORY.values()) if (o.tick - m.tick <= 25) seenRecent.push(m.c);

    // Determine if one unit should capture/hold our flank objective.
    const centreOpenTick = (R.centreOpensAt || 500);
    const myScore = o.score ? o.score[SIDE] : 0;
    const enScore = o.score ? o.score[1 - SIDE] : 0;
    const allyFlankState = (FLANK_ALLY && o.objectives && o.objectives[FLANK_ALLY.idx]) ? o.objectives[FLANK_ALLY.idx] : null;
    const centreState = (CENTRE && o.objectives && o.objectives[CENTRE.idx]) ? o.objectives[CENTRE.idx] : null;
    const wantFlankEarly = FLANK_ALLY && o.tick < centreOpenTick + 40 && (!allyFlankState || allyFlankState.owner !== SIDE);
    const wantFlankTiebreak = FLANK_ALLY && o.tick >= centreOpenTick + 120 &&
      centreState && centreState.state === "contested" && myScore <= enScore &&
      (!allyFlankState || allyFlankState.owner !== SIDE);
    const flankUnitIdx = (wantFlankEarly || wantFlankTiebreak) && aliveCount >= 2 ? 0 : -1;

    const assignedDmg = new Map();
    const orders = [];
    let aliveSeen = 0;

    for (let i = 0; i < units.length; i++) {
      const u = units[i];
      if (!u.alive) continue;
      const myAliveIdx = aliveSeen++;
      const spec = R.units[u.kind];
      const order = { id: u.id };
      const dodge = dodgeTarget(u, o);

      // Rank live targets dynamically with overkill prevention for this unit.
      const eligibleLive = o.contacts
        .filter(c => canHitKind(spec, c))
        .sort((a, b) => targetScore(b, cx, cy, assignedDmg) - targetScore(a, cx, cy, assignedDmg));

      let fireTarget = null;
      let fireLead = null;
      let bestBlockedTarget = null;
      for (const c of eligibleLive) {
        const d = hypot(c.x - u.x, c.y - u.y);
        if (spec.gun.mode === "direct" && d <= spec.gun.maxRange * 0.97 && d >= spec.gun.minRange) {
          const lp = leadPoint(u, spec, c);
          if (shotClear(u, spec, lp[0], lp[1]) && !friendlyBlocked(u, lp[0], lp[1], units)) {
            fireTarget = c; fireLead = lp; break;
          } else if (!bestBlockedTarget) {
            bestBlockedTarget = c;
          }
        } else if (spec.gun.mode === "indirect" && d <= spec.gun.maxRange * 0.95 && d >= spec.gun.minRange) {
          fireTarget = c; fireLead = leadPoint(u, spec, c); break;
        }
      }

      // Fallback pre-aim target if nothing has clear LOS right now.
      let aimTarget = fireTarget || bestBlockedTarget || eligibleLive[0] || null;
      if (!aimTarget && seenRecent.length) {
        const rec = seenRecent.filter(c => canHitKind(spec, c));
        if (rec.length) aimTarget = rec[0];
      }

      // Choose objective & flow field for this unit.
      const onFlank = (myAliveIdx === flankUnitIdx) && FLANK_ALLY && FLANK_ALLY_FIELD;
      const targetObj = onFlank ? FLANK_ALLY : CENTRE;
      const targetField = onFlank ? FLANK_ALLY_FIELD : CENTRE_FIELD;
      const targetSlot = onFlank ? [FLANK_ALLY.x, FLANK_ALLY.y] : (SLOTS.get(u.id) || [CENTRE.x, CENTRE.y]);

      let goal = chooseGoalPoint(u, targetField, targetSlot, targetObj);
      let wantMove = !!goal;
      let stopForShot = false;

      if (o.canMove && !dodge) {
        const near = hypot(u.x - targetSlot[0], u.y - targetSlot[1]) < 2.4 * FP;
        if (fireTarget) {
          const dist = hypot(fireTarget.x - u.x, fireTarget.y - u.y);
          const engageRange = spec.gun.mode === "direct" ? spec.gun.maxRange * 0.58 : 0;
          // Halt for a clean 0-dispersion shot when near slot, inside engageRange, or gun is nearly ready.
          if (near || dist <= engageRange || (u.reload <= 8 && dist <= spec.gun.maxRange * 0.85)) {
            stopForShot = true;
          }
        } else if (near && !bestBlockedTarget) {
          stopForShot = true;
        } else if (!wantMove || goal === targetSlot) {
          if (hypot(u.x - targetSlot[0], u.y - targetSlot[1]) < 0.6 * FP) stopForShot = true;
        }
      }

      if (!o.canMove) { wantMove = false; stopForShot = false; }
      if (dodge && o.canMove) {
        wantMove = true; goal = dodge; stopForShot = false;
        const st = getUS(u.id); st.backUntil = -1;
      }

      if (wantMove && !stopForShot && o.canMove && goal) {
        const mv = driveToward(u, spec, goal[0], goal[1], o, 1);
        order.throttle = mv.throttle; order.steer = mv.steer;
        const st = getUS(u.id);
        if (st.lx < 0) { st.lx = u.x; st.ly = u.y; st.lastProgressTick = o.tick; }
      } else if (o.canMove) {
        order.throttle = 0;
        // Front-armor angling: while halted & reloading, turn hull front (armor 20) toward primary threat.
        // Hold hull steady right before firing (reload <= 3) to avoid moveDispersion.
        if (aimTarget && spec.gun.mode === "direct" && u.reload > 3) {
          const faceAng = angleTo(u.x, u.y, aimTarget.x, aimTarget.y);
          const hdiff = angDiff(u.heading, faceAng);
          order.steer = Math.abs(hdiff) > 40
            ? clamp(Math.round(hdiff * FP / Math.max(1, spec.turnRate)), -FP, FP)
            : 0;
        } else {
          order.steer = 0;
        }
      }

      // Aim & fire logic.
      if (fireTarget && fireLead && spec.gun.mode === "direct") {
        order.aimAt = fireLead;
        const off = Math.abs(angDiff(u.turret, angleTo(u.x, u.y, fireLead[0], fireLead[1])));
        if (u.reload === 0 && (u.ammo === -1 || u.ammo > 0) &&
            off <= spec.gun.aimTolerance && liveSet.has(fireTarget.id)) {
          order.fire = true;
          // Record expected damage so teammates avoid overkill this tick.
          const estDmg = Math.max(15, (spec.gun.damage || 45) - 15);
          assignedDmg.set(fireTarget.id, (assignedDmg.get(fireTarget.id) || 0) + estDmg);
        }
      } else if (aimTarget && spec.gun.mode === "direct") {
        order.aimAt = leadPoint(u, spec, aimTarget);
      }

      orders.push(order);
    }
    return { units: orders };
  },
};
