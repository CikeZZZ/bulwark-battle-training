# Moonshot entry — verified practice result

The final `entry.py` was produced by Gemini CLI (gemini-4-neon-medium) working in an isolated sandbox with the public challenge kit. I then independently re-ran the official `score.py` with my own Python 3.12 venv on all five practice cities.

## Official practice score

| City | Score | Track km (ours / real) | People near (ours / real) | Mean detour (ours / real) | Cut off (ours / real) | Seconds |
|---|---:|---:|---:|---:|---:|---:|
| Berlin | 48.0 | 443 / 922 | 0.790 / 0.642 | 1.284 / 1.498 | 0.000 / 0.035 | 10 |
| Madrid | 63.0 | 447 / 710 | 0.790 / 0.734 | 1.289 / 1.454 | 0.000 / 0.128 | 7 |
| Seoul | 58.7 | 647 / 1101 | 0.790 / 0.725 | 1.322 / 1.422 | 0.000 / 0.048 | 13 |
| Vienna | 71.2 | 434 / 609 | 0.790 / 0.680 | 1.316 / 1.596 | 0.000 / 0.271 | 5 |
| Warsaw | 117.1 | 493 / 421 | 0.790 / 0.509 | 1.268 / 1.586 | 0.000 / 0.385 | 8 |

**Average score: 71.6** — real railway beaten in **5 of 5** practice cities. Official baseline `blob.py` scored 129.5 and beat 2 of 5.

The target margins were set to `target_share=0.79` and `detour_target=1.30` from the best raw `v4` solver; the conservative margins cost about 5 score points against the raw v4 result (66.7) but widen the safety margin for hidden cities. The chosen variant is deterministic, uses only `people`/`peaks` from the input JSON, and makes only short local spurs after building a bridge-free peak core.

## Submission text fields

Practice score: 71.6 (all 5 practice cities beaten)

How it works: A sparse two-edge-connected backbone is built on the city peaks from a combined Euclidean MST/TSP core, then improved with edge swaps and Weiszfeld smoothing to lower peak-to-peak detour. The backbone is bent toward populated cells and short exact-foot spurs are added until the population target is reached, while keeping peak-separating bridges at zero.

Change that saved the most track: Bending existing core edges toward population centres and pruning spurs back to their exact foot on that edge, instead of building long new branch lines to each cell.

Where it may fail: A hidden city whose real rail already covers more than 79% of people within 1 km, or has mean peak detour below about 1.30, or a peak geometry that makes the greedy coverage/edge-bending steps expensive. It can also spend more track than the real railway on compact, already-dense cities (as Warsaw's 117.1 sub-score shows).

Source and license: The entry was written by Gemini CLI for this challenge; the public kit is `github.com/LordSecretive/beat-the-slime-mould`. The original kit files were not modified. The entry uses only numpy, scipy, networkx and the Python standard library.
