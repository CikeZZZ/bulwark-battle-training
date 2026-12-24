# Moonshot entry — verified practice result

The final `entry.py` came from Gemini CLI (gemini-4-neon-medium) with the public challenge kit in an isolated sandbox. I then independently re-ran the official `score.py` on all five practice cities with Python 3.12.

## Official practice score — final v6

| City | Score | Track km (ours / real) | People near (ours / real) | Mean detour (ours / real) | Cut off (ours / real) | Seconds |
|---|---:|---:|---:|---:|---:|---:|
| Berlin | 45.4 | 419 / 922 | 0.783 / 0.642 | 1.317 / 1.498 | 0.000 / 0.035 | 22 |
| Madrid | 61.2 | 435 / 710 | 0.783 / 0.734 | 1.295 / 1.454 | 0.000 / 0.128 | 18 |
| Seoul | 56.5 | 622 / 1101 | 0.783 / 0.725 | 1.315 / 1.422 | 0.000 / 0.048 | 26 |
| Vienna | 68.2 | 415 / 609 | 0.783 / 0.680 | 1.315 / 1.596 | 0.000 / 0.271 | 17 |
| Warsaw | 111.0 | 467 / 421 | 0.783 / 0.509 | 1.284 / 1.586 | 0.000 / 0.385 | 20 |

**Average: 68.5** — real railway beaten in **5 of 5** practice cities. Official slime-mould baseline `blob.py`: 129.5, 2/5. The earlier submitted version scored 71.6.

The final variant uses a three-candidate peak core (Euclidean MST, TSP, Delaunay), marginal-detour pruning, edge swaps, Steiner Y-junctions, Weiszfeld smoothing, edge bending toward population, and short exact-foot spurs. Its practice margins are 78.3% population within 1 km (real max 73.4%) and mean detour at most 1.317 (real min 1.422); peak-separating bridges are zero. Deterministic; reads only `people`/`peaks` from the input JSON; uses numpy/scipy/networkx.

## Submission text fields

Practice score: 68.5 average on the five practice cities; all 5 cities beaten (official score.py, limit 90s per city).

How it works: Build candidate two-edge-connected peak backbones from Euclidean MST, TSP and Delaunay cores; prune edges by marginal detour, run edge swaps, add Steiner Y-junctions and smooth nodes to reduce peak-to-peak detour. Bend the resulting core edges toward populated cells and add short exact-foot spurs until population coverage reaches the target, while keeping peak-separating bridges at zero.

Change that saved the most track: Moving from an MST/TSP-only core to a three-candidate core with marginal-detour reverse-delete pruning, together with tighter spur trimming, cut about 3.1 points from the previous 71.6 version.

Where it may fail: A hidden city whose real railway already covers more than 78.3% of people within 1 km, has mean peak detour below about 1.32, or whose peak geometry makes the greedy coverage/edge-bending steps expensive; it may also use more track than a compact, already-dense real railway (Warsaw sub-score 111.0).
