// Head-to-head runner: node duel.mjs <our.js> <opponent.js|house:style> [seeds] [out.json]
import { readFileSync, writeFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import path from 'node:path';
import { runMatch, makeHouseBot, RULES_S3 } from './arena-sim.mjs';
const [ourFile, oppSpec, nArg, outFile] = process.argv.slice(2);
const seeds = Number(nArg || 10);
const ourSrc = readFileSync(ourFile, 'utf8');
function fresh(src) {
  globalThis.controller = undefined;
  new Function(src)();
  return globalThis.controller;
}
const results = [];
let wins = 0, losses = 0, draws = 0;
const seedList = Array.from({length: seeds}, (_, i) => ((i + 1) * 2654435769) >>> 0);
for (const seed of seedList) {
  for (const side of [0, 1]) {
    const me = fresh(ourSrc);
    const opp = oppSpec.startsWith('house:') ? makeHouseBot({style: oppSpec.slice(6), seed: 7}) : fresh(readFileSync(oppSpec, 'utf8'));
    const a = side === 0 ? me : opp;
    const b = side === 0 ? opp : me;
    let threw = 0;
    const wrappedA = side === 0 ? a : {
      draft: h => a.draft?.(h),
      hello: h => a.hello(h),
      tick: o => { try { return a.tick(o); } catch (e) { threw++; throw e; } }
    };
    const wrappedB = side === 1 ? b : {
      draft: h => b.draft?.(h),
      hello: h => b.hello(h),
      tick: o => { try { return b.tick(o); } catch (e) { threw++; throw e; } }
    };
    const { final } = runMatch(seed, wrappedA, wrappedB, { rules: RULES_S3 });
    const won = final.winner === side;
    if (won) wins++; else if (final.winner === null || final.winner === undefined) draws++; else losses++;
    results.push({ seed, side, won: won ? 1 : (final.winner === null ? 0.5 : 0), reason: final.reason, tick: final.tick, score: final.score, threw });
  }
}
console.log(JSON.stringify({ opponent: oppSpec, games: results.length, wins, losses, draws, winRate: +(100 * (wins + draws * 0.5) / results.length).toFixed(1), results }));
if (outFile) writeFileSync(outFile, JSON.stringify(results, null, 2));
