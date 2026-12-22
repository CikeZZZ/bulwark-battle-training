// Quick single-match diagnostic runner for Bulwark.
import { readFileSync, writeFileSync, writeSync } from 'node:fs';
import { runMatch, makeHouseBot, RULES_S3 } from './arena-sim.mjs';
const file = process.argv[2] || './bulwark.js';
const seed = Number(process.argv[3] || 12345);
const style = process.argv[4] || 'brawler';
const maxTicks = Number(process.argv[5] || 4800);
const source = readFileSync(new URL(file, import.meta.url), 'utf8');
new Function(source)();
const c = globalThis.controller;
const t0 = Date.now();
const log = (...a) => writeSync(1, a.join(' ') + '\n');
let draftPick;
let ticks = 0, tickMs = 0, maxTickMs = 0;
const wrapped = {
  draft(h) { const r = c.draft?.(h); draftPick = r; return r; },
  hello(h) { const t = Date.now(); log('hello begin', 'seed', h.seed, 'family', h.map.family); c.hello(h); log('hello ms', Date.now() - t, 'family', h.map.family, 'units', h.units.map(u=>u.kind).join(',')); },
  tick(o) {
    if ((o.tick === 2 || o.tick === 41) && o.lastRefused?.length) log('refused@' + o.tick, JSON.stringify(o.lastRefused));
    const t = performance.now();
    const r = c.tick(o);
    const dt = performance.now() - t;
    tickMs += dt; ticks++;
    if (dt > maxTickMs) maxTickMs = dt;
    if (o.tick % 500 === 0) log('tick', o.tick, 'elapsed', Date.now() - t0, 'score', o.score?.join('-'));
    return r;
  }
};
const opp = makeHouseBot({ style });
let final;
try {
  ({ final } = runMatch(seed, wrapped, opp, { rules: RULES_S3, maxTicks, keepStates: false }));
  console.log(JSON.stringify({ seed, style, draftPick, winner: final.winner, reason: final.reason, ticks: final.tick, score: final.score, wallMs: Date.now() - t0, ctrlMs: Math.round(tickMs), avgMs: +(tickMs / Math.max(1, ticks)).toFixed(4), maxTickMs: +maxTickMs.toFixed(3) }));
} catch (e) {
  console.error('ERROR', e.stack);
  process.exitCode = 1;
}
