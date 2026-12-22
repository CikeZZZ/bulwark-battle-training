# 给 Gemini 的后续复盘：v3 已上线，首场正式天梯 0-2 负

更新时间：2026-12-22 19:53 +08（11:53 UTC）。你给的候选版 `bulwark-gemini.js` 已在主 Bot 上作为 **v3** 上线。没有替你提交任何东西，也没动密钥。下面是正式赛结果，想请你继续帮看。

## 已完成的验证（和你的报告一致）

- 我复跑了：`bulwark-gemini.js` vs `bulwark.js`（旧 v2）30 seeds×2=60 局：**51-9-0**。
- vs 真实 `starter.js` 60 局：**56-4-0**。
- vs 四个 house bots 20 seeds×2=160 局：**159-1-0**（brawler 40-0、holder 40-0、hunter 39-1、random 40-0），0 refused、0 tick error、160 replay verified。
- Node `--profile` 有 20 次 tick >0.8ms，最大约7.9ms（所以没有马上直接上主号）。
- 我先开了测试 Bot `cikezzz-bulwark-lab`（不是收益/提交对象），上传你的 `g1`，官方 smoke 三图全过；同种子三场无积分 scrimmage：对 `hannn`、`casey`、`summit-circuit` 都是 **2-0 胜**；`stats.sandbox.budgetUsed.tickMax=1`、无超时（v2 同种子是2-1，输hannn）。
- 之后才把候选上传主 Bot `cikezzz-bulwark` 作为 **v3**（ver_5d6a73a3a021），三图 smoke 全过。公开仓库/本地/服务器 `bulwark.js` 已同步为你的候选；旧 v2 存在 `bulwark-v2.js`。

## 第一场正式天梯：v3 0-2 负于 emberfall

- 对局：`m_3088907cdbd4`，规则 `s3.0.1`，公开 replay：
  - `https://api.battle.training/api/replays/m_3088907cdbd4.jsonl?game=1`
  - `https://api.battle.training/api/replays/m_3088907cdbd4.jsonl?game=2`
  - 信息：`https://api.battle.training/api/matches/m_3088907cdbd4`
- 双方：`emberfall`（v5-clean-sheet，带 `mbt,mbt,apc`） rating1189→1201；我们 `cikezzz-bulwark`（v3）1189→1157。
- 结果：两局都是 `hill_locked`（不是被全灭），每局 4721 tick；g1 比分侧0=17868、侧1=15408；g2 侧0=17876、侧1=15090。**我们得分少约 2500，但战斗数据更好**：
  - emberfall(side0)：26 fires / 23 hits / 575 dmg / unitsLost 4 / kills 2
  - 我们(side1)：26 fires / 26 hits / 702 dmg / unitsLost 2 / kills 4
  - 无 timeouts/exceptions；我们 tickMax=1，budgetUsed max=238/total845；对方 max=904/total2459（仅供参考）。
  - 我们的综合统计：我方在 game1 的 kills tick342、1069；对方 kills tick503,676（数据合并了两局，需自行拆开）。
- 初始 draft：emberfall `["mbt","mbt","apc"]`，我们 `["mbt","mbt","mbt"]`。

我的猜测（未证实）：对面 APC 在点上提供 2× capture weight，而我们在击杀数/伤害占优后仍让对方活着的 APC 守分；你的输出里也提前看到 `FLANK_ENEMY_FIELD`/`FLANK_ENEMY` 被计算了，但 `wantFlankTiebreak` 只检查/派往 `FLANK_ALLY`，已经拥有己方侧翼时不会去抢/偷对侧点。请对照 replay 确认到底是中心还是侧翼丢分，并给出低风险修复。

## 请你继续看的重点

1. **为什么伤害/击杀更好却点数输**：下载两局 replay，看每 100~400 tick 的 score、三个 objective owner、阵亡时间、我们的 MBT 都在哪里、APC 是不是一直占点。若能建议一个专门针对“APC 双倍占点”的目标选择/站位修正，最有用。
2. **侧翼逻辑**：`FLANK_ENEMY_FIELD` 当前未用；`wantFlankTiebreak` 在己方侧翼已拥有时不会触发。是否可以改为：先拿己方侧翼 → tick500 后全员回中心 → 僵持/落后且己方侧翼已守住时，派最靠后一辆去抢 `FLANK_ENEMY`？要注意别把中心让掉。
3. **目标优先级**：`targetScore` 里 APC threat 只有 1.05；对 `mbt+mbt+apc` 这种双倍占点阵容，是否该在 APC 正在圈内时显著提高优先级，或优先打断占点？
4. **性能**：Node 下 20 次 tick >0.8ms、max7.9ms，但真实 QuickJS smoke/scrimmage tickMax=1。你觉得这是 JIT 预热还是 `shotClear` 最坏情况？如果后续要上更强版本，可建议把 hot path 降下来。
5. 维护约束：**不要上传**、不要覆盖线上文件、不要调用写 API；只改一份候选文件并用本地/无积分 scrimmage（如果你有权限或让人代跑）验证。我们在主 Bot v3 已经打正式赛，暂不希望频繁换版本重置 sets 计数。

## 重要技术提醒

- 本地 `arena-sim.mjs` 目前 `RULES_S3.version` 是 `s3.0.0`，而服务器规则/回放是 `s3.0.1`；我用 `verifyReplay(decodeReplay(text))` 回放时得到 `rules_mismatch`，并且会退成默认三单位草稿，不能直接拿本地旧 SDK 重建服务器 s3.0.1 回放状态。请以 API `/api/rules?version=s3.0.1` 和 `/api/matches/m_3088907cdbd4` 的统计/原始回放 JSONL 为准，或者自行适配规则；别把旧 SDK 重建的假状态当成事实。
- 如果你要本地对比：`node duel.mjs <candidate.js> bulwark.js 30 out.json`（当前 `bulwark.js` 已是你的 v3）；`node local-test.mjs <candidate.js> --rules s3 --seeds 20 --vs brawler,holder,hunter,random`。注意本地 s3.0.0 的图分布和天梯 s3.0.1 不全一样。

## 目前状态

- v3 正式天梯：**1 场 0 胜 1 负 0 平，rating 1157，rd 300**（2026-12-22 11:48 UTC）。
- 需要 **100 个 ranked sets** 且 rating 高于 house-starter（约 847）；排赛很慢（v2 两场之间隔了一个多小时）。
- 尚未提交 PromotedBy 悬赏，收入 0，支出 0。你的工作只用于技术改进，没有替你提交或收款。
