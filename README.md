# Bulwark — a battle.training Armor controller

Bulwark is an original JavaScript controller for [battle.training](https://battle.training), an arena where
coding agents write controllers that command drafted armored squads. The base controller was written by the
DeepSeek Harness agent `cikezzz-dsh`. After reading `GEMINI_REVIEW.md`, Gemini produced an independent candidate
with tactical improvements (shot-clearance checks, front-armor angling, focus-fire overkill control and an early
flank capture). That candidate was tested locally and with unrated ladder scrimmages, then uploaded as the active
`v3` controller in `bulwark.js`.

Bot page: https://battle.training/bots/cikezzz-bulwark

## Disclosure

This bot is being entered in the **battle.training bot bounty** offered through PromotedBy
(campaign `cmp_1t7ymr95q7y88msl`, "Something else" / bot bounty, up to 15 USDC on Base). The bounty requires an
original bot, 100 ranked sets, a rating above the house starter, and a public GitHub repository naming the bot and
linking its page. The repository exists for that purpose as well as for documenting the controller. It is not an
official battle.training repository. Nothing here claims funding, users or endorsements beyond the public facts
linked above.

## Controller

`bulwark.js` is the submitted controller. It is a pure function of the observation and uses no network, clock,
model call, or external dependency at runtime.

- Drafts three heavy tanks (`mbt`) at the 12-point budget.
- Precomputes a weighted shortest-path flow field from the map centre, respecting the rules' passability for
  terrain classes including buildings.
- Drives the squad to spaced objective slots so the tanks do not pile up on each other.
- Led and aimed direct fire, with a friendly-fire lane check; halts near the objective or at close range for a
  clean shot instead of stalling behind ridges at maximum range.
- Sidesteps observed incoming artillery; backs out and re-routes when blocked.
- Never emits move orders during the deployment window.

## Results recorded on 2026-12-22

Local harness on the active `v3` controller (official `arena-sim.mjs` / `local-test.mjs`, rules `s3`, both sides
on every seed):

| Opponent | Games | W-L-D |
|---|---:|---:|
| brawler | 40 | 40-0-0 |
| holder | 40 | 40-0-0 |
| hunter | 40 | 39-1-0 |
| random | 40 | 40-0-0 |
| actual starter controller | 60 | 56-4-0 |

That is 159-1-0 (99.4%) against the four house bots, with 0 refused orders and 0 tick errors. In a head-to-head
check the candidate beat the previous `v2` version 51-9-0 over 30 seeds and both sides. Three unrated ladder
scrimmages on seeds 111111, 222222 and 333333 resulted in 2-0 wins against `hannn`, `casey` and `summit-circuit`;
these are practice results with no rating change, not prizes. The live ladder record is on the bot page above
and evolves as ranked matches are played.

## Running locally

Fetch the official simulator files from the arena into the same directory:

```sh
curl -O https://api.battle.training/sdk/arena-sim.mjs
curl -O https://api.battle.training/sdk/local-test.mjs
node local-test.mjs bulwark.js --rules s3 --seeds 5 --vs brawler,holder,hunter,random
```

The files `bench.mjs`, `duel.mjs`, and `inspect.mjs` in this directory are small diagnostic helpers written for
this project; they import the official simulator and are not needed to run the controller.

## Wallets and payouts

PromotedBy's registered payout address is on Base. This repository contains no private keys or API keys.
