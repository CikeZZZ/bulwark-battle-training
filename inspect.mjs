// Inspect one local match: node inspect.mjs <seed> <ourside> [opponent-file-or-house:style] [ourfile]
import { readFileSync } from 'node:fs';
import { runMatch, makeHouseBot, RULES_S3 } from './arena-sim.mjs';
const seed = Number(process.argv[2] || 3041712726);
const ourSide = Number(process.argv[3] || 0);
const oppSpec = process.argv[4] || './starter.js';
const ourFile = process.argv[5] || './bulwark.js';
function fresh(src) { globalThis.controller = undefined; new Function(src)(); return globalThis.controller; }
const me = fresh(readFileSync(ourFile, 'utf8'));
const opp = oppSpec.startsWith('house:') ? makeHouseBot({style: oppSpec.slice(6), seed: 7}) : fresh(readFileSync(oppSpec, 'utf8'));
const events = [];
const timeline = [];
let last = new Map();
const opts = { rules: RULES_S3, keepStates: false, onTick(st, ev) {
  for (const e of ev) {
    if (['fire','hit','splash','destroyed','shot','miss','mine','smoke'].includes(e.kind) || e.kind) events.push({t:st.tick, ...e});
  }
  if (st.tick % 100 === 0 && st.tick >= 100 && st.tick <= 1100) timeline.push({ t: st.tick, units: st.units.map(u => `${u.side}${u.kind}${u.id}@${(u.x/65536).toFixed(1)},${(u.y/65536).toFixed(1)}hp${u.hp}${u.alive ? '' : 'X'}`) });
} };
const { final, replay } = runMatch(seed, ourSide === 0 ? me : opp, ourSide === 0 ? opp : me, opts);
console.log('FINAL', JSON.stringify({winner:final.winner, reason:final.reason, tick:final.tick, score:final.score}));
console.log('UNITS');
for (const u of final.units) console.log(u.side, u.kind, 'id',u.id,'alive',u.alive,'hp',u.hp,'x',(u.x/65536).toFixed(1),'y',(u.y/65536).toFixed(1),'ammo',u.ammo,'kills?',u.kills);
const counts = {};
for (const e of events) { const k=e.kind; counts[k]=(counts[k]||0)+1; }
console.log('EVENT COUNTS', JSON.stringify(counts));
const owner = new Map();
const shots = new Map(), hits = new Map(), damage = new Map();
for (const e of events) {
  if (e.kind === 'fire') { owner.set(e.shell, e.unit); shots.set(e.unit, (shots.get(e.unit) || 0) + 1); }
  if (e.kind === 'hit') {
    const o = owner.get(e.shell);
    if (o !== undefined) { hits.set(o, (hits.get(o) || 0) + 1); damage.set(o, (damage.get(o) || 0) + e.damage); }
  }
  if (e.kind === 'destroyed') {
    console.log('DESTROYED', 'tick', e.t, 'victim', e.unit, 'by', e.by ?? owner.get(e.shell));
  }
}
console.log('PER UNIT: id side kind | shots hits dmg | finalHP ammo');
const all = new Map();
for (const u of final.units) all.set(u.id, { side: u.side, kind: u.kind, hp: u.hp, ammo: u.ammo });
for (const [id, val] of all) console.log(id, val.side, val.kind, '|', shots.get(id) || 0, hits.get(id) || 0, damage.get(id) || 0, '|', val.hp, val.ammo);
console.log('HILL/END EVENTS', JSON.stringify(events.filter(e => e.kind === 'hill' || e.kind === 'end')));
console.log('TIMELINE');
for (const t of timeline) console.log(t.t, t.units.join(' | '));
const bl = {};
for (const e of events) if (e.kind === 'blocked') bl[e.unit + ':' + e.reason] = (bl[e.unit + ':' + e.reason] || 0) + 1;
console.log('BLOCKED', JSON.stringify(bl));
