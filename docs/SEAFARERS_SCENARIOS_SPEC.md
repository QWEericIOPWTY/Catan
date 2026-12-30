# 卡坦岛《航海家》官方全剧本扩展标准文档（CATAN: Seafarers 5th Edition Scenarios Spec）

- **适用项目**：`D:\Desktop\catan`（零依赖 Python 规则引擎 + HTTP/SSE 联机服务 + SVG Web 前端）
- **前置基础**：本文档建立在已完成并验收的 `docs/SEAFARERS_SPEC.md`（`seafarers_shores`《新海岸》+ `seafarers_fog`《迷雾岛》）之上，完整补齐官方 **5th Edition《卡坦岛：航海家》剩余全部 6 大经典剧本**（连同已上线的 2 个剧本，共覆盖官方全部 8 个标准机制剧本）。
- **零回归红线**：既有 `standard`（10 分）、`1v1_fast`（15 分）、`seafarers_shores`（14 分）、`seafarers_fog`（12 分）的行为、房间协议、UI 布局与现有 `tests/`（54 项测试）必须 **100% 零回归**。
- **Render Free 与移动端低功耗红线**：零第三方 Python 依赖；严禁 60fps 持续 SVG 动画、严禁 `feGaussianBlur`/`feDropShadow`、移动端维持 `backdrop-filter: none` 与平移/捏合 rAF 帧合并；新增美术素材均使用轻量 WebP 或纯向量图标。

---

## 一、官方 8 大剧本总览与三阶段拆分

| 官方序号 | 模式标识 `mode` | 中文名称 | 默认目标分 | 地图格数 | 核心专属机制 | 实施阶段 |
| :---: | :--- | :--- | :---: | :---: | :--- | :---: |
| 1 | `seafarers_shores` | 《新海岸》 | 14 分 | 42/35 格 | 主岛 + 3 外岛（首次登外岛 +2 分）、金河、海盗船 | **已完成** |
| 3 | `seafarers_fog` | 《迷雾岛》 | 12 分 | 42 格 | 两起始岛 + 12 格动态迷雾翻牌与即时资源奖励 | **已完成** |
| 2 | `seafarers_four_islands` | 《四岛群岛》 | 13 分 | 42 格 | 4 座均衡岛屿任意开局，登陆**非己方起始岛**各 +2 分 | **PR 1** |
| 4 | `seafarers_desert` | 《穿越沙漠》 | 12 分 | 42 格 | 主大陆被 3 格沙漠带截断，穿沙漠或出海登外带/外岛各 +2 分 | **PR 1** |
| 5 | `seafarers_tribe` | 《遗忘的部族》 | 13 分 | 48 格 | 主岛无港；外围 6 小岛禁建村，靠船领取 VP/发展卡/**可搬运港口** | **PR 2** |
| 6 | `seafarers_cloth` | 《卡坦岛的布匹》 | 14 分* | 48 格 | 禁用最长路；连线 8 座土著村产布（2 匹 = 1 分）；≤3 村有布触发终局 | **PR 2** |
| 7 | `seafarers_pirates` | 《海盗群岛》 | 10 分+要塞 | 48 格 | 无强盗/无两张奖励卡；海盗舰队按小骰巡航袭击；骑士改战舰攻要塞 | **PR 3** |
| 8 | `seafarers_wonders` | 《卡坦岛的奇观》 | 4级奇观或10分* | 48 格 | 5 座唯一奇观（前置条件 + 4 级资源建造）；首登外岛 +1 分 | **PR 3** |

> 公共前提：所有 `seafarers_*` 模式均满足 `config.is_seafarers == True`（已有 `self.mode.startswith("seafarers_")` 自动兼容！），默认共享船只建造/移动 5 条限制、金河并选防死锁、混合最长路线（除非剧本显式禁用）。

---

## 二、PR 1 剧本规范：岛屿与荒漠拓荒包（`seafarers_four_islands` + `seafarers_desert`）

### 2.1 剧本 2：《四岛群岛》（`seafarers_four_islands`）

#### 官方规则与边界裁定
1. **获胜条件**：回合内率先达到 **13 胜利分**。
2. **自由开局（无主岛限制）**：
   - 4 座岛屿 `island_id ∈ {0, 1, 2, 3}` **全部允许**放置初始 2 座村庄及初始道路/船只。
   - 记录每位玩家开局 2 座村庄所在岛屿集合 `player.starting_island_ids: Set[int]`（注意：若某座初始村庄邻接的岛屿为 `iid`，开局放置 `place_setup_settlement` 时即将该 `iid` 写入 `starting_island_ids`）。
3. **非起始岛拓荒奖励（+2 永久公开分）**：
   - 常规建村（`build_settlement`）时，若该顶点所在岛屿 `iid` 满足 `iid not in player.starting_island_ids` 且 `iid not in player.island_bonus_ids`，立即奖励 **+2 永久公开胜利分**（记入 `player.bonus_vp` 与 `player.island_bonus_ids`，触发 `island_bonus_earned` 事件）。
   - 若某玩家开局 2 村分别放在岛 0 和岛 1，则他只在首登岛 2、岛 3 时各获 +2 分；若开局 2 村都在岛 0，则首登岛 1、2、3 均可各获 +2 分（严格对齐官方规则！）。
4. **强盗与海盗船**：无沙漠格，`default_robber_tile_id = None`（棋盘外，首次掷 7 / 打骑士入场），海盗船始于中央海峡 `(2, 0)`。

#### 数学验证 42 格精确坐标模板（6 行 × 7 列，宽高比 `1.40`，2/3/4 人通用）
- **42 格基础外框 `SEAFARERS_FRAME_42`**：
  - `r=-2`: `q ∈ [0..6]`；`r=-1`: `q ∈ [-1..5]`；`r=0`: `q ∈ [-1..5]`；`r=1`: `q ∈ [-2..4]`；`r=2`: `q ∈ [-2..4]`；`r=3`: `q ∈ [-3..3]`。
- **4 座互不相连岛屿（共 22 陆地格，已校验每岛连通且两两严格被海洋隔开）**：
  - 岛 0（西北，6 格）：`(0,-2), (1,-2), (2,-2), (-1,-1), (0,-1), (1,-1)`
  - 岛 1（东北，5 格）：`(5,-2), (6,-2), (4,-1), (5,-1), (4,0)`
  - 岛 2（西南，5 格）：`(-2,1), (-1,1), (-2,2), (-1,2), (-2,3)`
  - 岛 3（东南，6 格）：`(2,2), (3,2), (4,2), (1,3), (2,3), (3,3)`
- **海洋格（20 格）**：`SEAFARERS_FRAME_42` 中除去以上 22 格的全部坐标。
- **地形配比（22 格，无沙漠）**：`forest ×5, pasture ×5, fields ×4, hills ×4, mountains ×4`（洗牌分配，保证每座岛至少包含 3 种不同资源）。
- **数字片（22 枚）**：`[2, 3, 3, 4, 4, 4, 5, 5, 5, 6, 6, 8, 8, 9, 9, 9, 10, 10, 10, 11, 11, 12]`（红数 `6, 8` 互不相邻，每座岛至少分配 1 枚红数）。
- **港口（9 个）**：5 专港 + 4 个 `3:1` 港，在 4 座岛的外缘海岸边均匀分布（岛 0/3 各 2–3 港，岛 1/2 各 2 港，任意两港顶点不重叠）。

---

### 2.2 剧本 4：《穿越沙漠》（`seafarers_desert`）

#### 官方规则与边界裁定
1. **获胜条件**：回合内率先达到 **12 胜利分**。
2. **开局限制**：初始 2 座村庄只能建在**主大陆（`island_id == 0`，含产资源格及沙漠边缘，但不允许只邻接西北外带 `island_id == 1` 或外岛 `island_id ∈ {2, 3}`）**。
   - **关键边界裁定**：主大陆 3 格沙漠带与西北外带相邻的公共顶点同时邻接 `island_id == 0`（沙漠）与 `island_id == 1`（外带）；开局建村**严禁**放在同时邻接 `island_id >= 1` 的顶点（即 `setup=True` 要求该顶点相邻的所有陆地格 `island_id` 必须全部为 `0`），杜绝玩家开局直接白嫖西北外带或跳步穿沙漠！
3. **外区开拓奖励（+2 永久公开分）**：
   - 首次在西北沙漠外带（`island_id == 1`）或两座外岛（`island_id == 2, 3`）建造村庄时，每区立即获得 **+2 永久公开胜利分**（复用 `island_bonus_ids` 与 `bonus_vp`，玩家既可修陆路跨沙漠登陆 `island_id == 1`，也可造船绕海登陆）。
4. **初始强盗/海盗**：强盗始于主大陆沙漠格 `(0, -1)`；海盗船始于东南海峡 `(4, 0)`。

#### 数学验证 42 格精确坐标模板（复用 `SEAFARERS_FRAME_42`，宽高比 `1.40`）
- **主大陆产资源区（14 格，`island_id = 0`）**：
  - `(2,-2), (3,-2), (4,-2), (1,-1), (2,-1), (3,-1), (1,0), (2,0), (3,0), (0,1), (1,1), (2,1), (0,2), (1,2)`
- **沙漠隔离带（3 格，`terrain = "desert"`, `island_id = 0`）**：
  - `(1,-2), (0,-1), (0,0)` — 已校验严格隔开主大陆产资源区与西北外带（零直接相邻边！）。
- **西北沙漠外带（3 格，`island_id = 1`）**：`(0,-2), (-1,-1), (-1,0)`（含 1 块金河）。
- **外岛 2（正东，3 格，`island_id = 2`）**：`(6,-2), (5,-1), (5,0)`（含 1 块金河）。
- **外岛 3（东南，3 格，`island_id = 3`）**：`(3,2), (2,3), (3,3)`。
- **海洋格（16 格）**：`SEAFARERS_FRAME_42` 中剩余 16 格。
- **地形与数字片**：
  - 主大陆 14 格：`forest ×3, pasture ×3, fields ×3, hills ×3, mountains ×2`，数字片 `[2, 3, 4, 4, 5, 5, 6, 6, 8, 8, 9, 9, 10, 11]`（红数不相邻）。
  - 外区 9 格（外带 3 + 外岛 6）：`gold ×2, hills ×2, mountains ×2, fields ×1, pasture ×1, forest ×1`（2 块金河分别置于 `island_id=1` 和 `island_id=2`），数字片 `[3, 4, 5, 6, 8, 9, 10, 11, 12]`（红数不相邻、金河不配双红）。
- **港口（9 个）**：5 专港 + 4 个 `3:1` 港沿主大陆海岸边均匀放置。

---

## 三、PR 2 剧本规范：部族礼物与丝绸贸易包（`seafarers_tribe` + `seafarers_cloth`）

### 3.1 48 格统一大图外框 `SEAFARERS_FRAME_48`（宽高比 `1.58`）
PR 2 与 PR 3 的 4 个扩展剧本统一使用 6 行 × 8 列 `SEAFARERS_FRAME_48`：
- `r=-2`: `q ∈ [0..7]`；`r=-1`: `q ∈ [-1..6]`；`r=0`: `q ∈ [-1..6]`；`r=1`: `q ∈ [-2..5]`；`r=2`: `q ∈ [-2..5]`；`r=3`: `q ∈ [-3..4]`。

### 3.2 剧本 5：《遗忘的部族》（`seafarers_tribe`）

#### 官方规则与边界裁定
1. **获胜条件**：回合内率先达到 **13 胜利分**。
2. **主岛无港 & 部族小岛禁建村**：
   - 中央主岛（15 格，`island_id = 0`）开局 **0 个港口**，所有初始 2 村建于主岛。
   - 外围 6 座 1 格部族小岛（`island_id = 1..6`）**无数字片、不产资源、永久禁止建造村庄**（`tile.buildable = False`，`legal_settlement_vertices` 过滤掉仅邻接不可建村陆地的顶点）。
3. **部族馈赠点（`board.tribe_gifts: Dict[int, Dict[str, Any]]`，按 `edge_id` 索引）**：
   - 在 6 座部族小岛面向海域的海岸边上共放置 **18 份**部族馈赠（每座小岛 3 条间隔海岸边，洗牌分配）：
     - **8 份胜利分筹码**：`{"kind": "vp", "vp": 1, "claimed_by": None}`
     - **4 份发展卡**：`{"kind": "dev_card", "claimed_by": None}`（从主发展卡堆或独立部族发展卡池抽取；为了不耗空主发展卡堆，按官方规则使用主 `dev_deck` 弹出 1 张，若主堆空则改为 +1 资源或跳过，无死锁）
     - **6 座可搬运港口**：`{"kind": "harbor", "port_type": pt, "claimed_by": None}`（5 专港 `wood/brick/sheep/wheat/ore` + 1 个 `3:1`）
   - **触发条件**：玩家通过 `build_ship`、`move_ship` 或 `place_road_building_ship` 将船只放置到某条存在未领取 `tribe_gifts[edge_id]` 的边上时立即触发（每条边仅可被首次抵达者领取 1 次）：
     - `vp`：`player.bonus_vp += 1`，记 `tribe_gift_claimed`，立刻检查胜利。
     - `dev_card`：若 `dev_deck` 非空，弹出 1 张加入 `player.new_dev_cards`（当回合不可打出，若抽到 `victory_point` 立即计分并检查胜利！），记 `tribe_gift_claimed`。
     - `harbor`：扫描玩家当前拥有己方村庄/城市且**尚未绑定任何港口**的**主岛海岸边**（`legal_harbor_placement_edges(player_id)`，需满足邻接己方主岛海岸建筑且该边两顶点均无已有港口）：
       - 若存在 ≥ 1 条合法边：保存 `self.pending_harbor_type = port_type` 与 `self._phase_after_harbor`（与 `_phase_after_gold_pick` 相同逻辑，妥善衔接 `ROAD_BUILDING` 与 `MAIN`！），进入新阶段 **`Phase.PLACE_HARBOR`**；玩家调用 `place_tribe_harbor(player_id, edge_id)` 后动态向 `board.ports` 追加该港口并刷新 `vertex.port_type`，随即恢复 `_phase_after_harbor`！
       - 若当前无任何合法空海岸建筑边：按官方规则港口作废（写 `tribe_harbor_forfeited` 日志），直接继续游戏，绝不死锁！
4. **防作弊投影**：部族馈赠在官方规则中是**正面朝上公开可见**的（玩家需规划航线去抢港口或胜利分，仅发展卡本身在领取前背面朝上未知具体卡种）。

#### 数学验证 48 格精确坐标模板
- **主岛（15 格，`island_id = 0`）**：
  - `(2,-1),(3,-1),(4,-1), (1,0),(2,0),(3,0),(4,0), (1,1),(2,1),(3,1),(4,1), (0,2),(1,2),(2,2),(3,2)`
  - 地形（15 格，含 1 沙漠）：`forest ×3, pasture ×3, fields ×3, hills ×3, mountains ×2, desert ×1`；数字片（14 枚）：`[2, 3, 4, 4, 5, 5, 6, 6, 8, 8, 9, 9, 10, 11]`（红数不相邻）。
- **6 座部族小岛（每岛 1 格，`buildable = False`，已校验两两互不相邻且与主岛严格隔海）**：
  - `(0,-2), (7,-2), (6,0), (4,3), (-2,3), (-1,0)`（地形统一标记 `terrain = "tribe_island"` 或 `"pasture"` 且 `number = None, buildable = False`）。
- **海洋格（27 格）**：`SEAFARERS_FRAME_48` 其余 27 格；海盗始于 `(0, 0)`，强盗始于主岛沙漠。

---

### 3.3 剧本 6：《卡坦岛的布匹》（`seafarers_cloth`）

#### 官方规则与边界裁定
1. **获胜条件（双结局触发）**：
   - **条件 A（常规达标）**：行动者在自己回合内总分达到 **14 胜利分**（`victory_points = 14`），立即获胜。
   - **条件 B（布匹枯竭终局）**：每次有村庄布匹归零时检查全图剩余 `cloth_left > 0` 的土著村庄数量；若剩余有布村庄数 **≤ 3 座**，标记终局（按官方规则在触发该条件的当前回合结束或立即结算：此处统一裁定为**立即结算**，所有玩家按 `total_vp` 从高到低排名，平分按 `player.cloth` 多者胜，仍平分按当前行动者优先）。
2. **禁用最长贸易路线**：`config.use_longest_road = False`（本剧本无最长路线 +2 分牌，`_recompute_longest_road()` 直接跳过不发牌，前端自动隐藏最长路线锦旗）。
3. **土著村庄（`board.villages: Dict[int, Dict[str, Any]]`，按 `vertex_id` 索引）**：
   - 在中央海峡 4 座 1 格土著小岛上各设 **2 个对向海岸顶点**，共 **8 座土著村庄**，分别分配数字片 `[2, 3, 4, 5, 6, 8, 9, 10]`，每座初始 `cloth_left = 5`（总计 40 匹布）。
   - 土著小岛 `buildable = False`，所有土著村庄顶点禁止建村。
   - **首次连线奖布**：玩家通过 `build_ship` / `move_ship` / `place_road_building_ship` 让自己的船只首次触碰到某座土著村庄顶点 `vid`（此前该玩家没有船连到 `vid`），若 `village["cloth_left"] > 0`，立即领取 **1 匹布**（`village["cloth_left"] -= 1`, `player.cloth += 1`，写 `cloth_collected` 日志），并检查胜利/枯竭终局。
   - **掷骰产布**：掷出某土著村庄的数字（且该小岛无强盗？本剧本小岛无陆地强盗，强盗仅在双主岛；海盗船停在邻接该村庄的海域时，按官方 FAQ 海盗船**不阻止**村庄产布，只阻止造/移船），所有有至少 1 艘船连到该村庄的玩家各领 **1 匹布**；若 `cloth_left` 不足需领人数，则从当前回合玩家起顺时针依次各领 1 匹直至 `cloth_left == 0`。
4. **布匹计分**：每 **2 匹布 = +1 公开胜利分**（`cloth_vp = player.cloth // 2`，单独 1 匹不计分；实时计入 `public_vp`、`total_vp` 与 `score_breakdown()`）。
5. **海盗船劫布**：本剧本中 `legal_steal_targets(..., raider="pirate")` 额外允许目标为「有手牌 **或** 有布匹（`cloth > 0`）」的相邻对手；`_execute_steal` 在 `seafarers_cloth` 海盗掠夺时将对手的 `cloth`（标为 `"__cloth__"`）纳入随机池或优先抢牌（规范明确：随机池含全部手牌 + `cloth` 份 `"__cloth__"`，抽中 `"__cloth__"` 则转移 1 匹布并记录 `pirate_stole_cloth`，完整还原官方布匹可被海盗劫走规则！）。

#### 数学验证 48 格精确坐标模板
- **西主岛（9 格，`island_id = 0`）**：`(0,-2),(1,-2), (-1,-1),(0,-1), (-1,0),(0,0), (-2,1),(-1,1), (-2,2)`
- **东主岛（9 格，`island_id = 0`）**：`(7,-2), (5,-1),(6,-1), (5,0),(6,0), (4,1),(5,1), (3,2),(4,2)`
  - 双主岛共 18 格（无沙漠）：`forest ×4, pasture ×4, fields ×4, hills ×3, mountains ×3`，数字片（18 枚）：`[2, 3, 3, 4, 4, 5, 5, 6, 6, 8, 8, 9, 9, 10, 10, 11, 11, 12]`（两岛各自红数不相邻）；8 个港口（5 专港 + 3 个 `3:1`）均分于双主岛外缘（西 4 东 4）。
- **4 座土著小岛（每岛 1 格，`buildable = False`，已校验互不相邻且与双主岛隔海）**：`(3,-2), (2,0), (0,2), (1,3)`。
- **海洋格（26 格）**：`SEAFARERS_FRAME_48` 其余 26 格；强盗始于 `None`，海盗始于 `(3, 0)`。

---

## 四、PR 3 剧本规范：海盗据点与世界奇观包（`seafarers_pirates` + `seafarers_wonders`）

### 4.1 剧本 7：《海盗群岛》（`seafarers_pirates`）

#### 官方规则与边界裁定
1. **获胜条件（双重硬约束）**：
   - 行动者在自己回合内**必须同时满足**：① **已攻克己方颜色的海盗要塞**（`player.conquered_fortress == True`） **且** ② **总胜利分 ≥ 10 分**（`victory_points = 10`）。
   - **禁用陆地强盗、禁用最长路线、禁用最大军队**：`use_longest_road = False`, `use_largest_army = False`, `robber_tile_id = None`。
2. **海盗舰队环形巡航与自动袭击（每次掷骰前于产出结算）**：
   - 地图预定义 10 格顺时针闭合海洋轨道 `board.pirate_track`（见下坐标模板），初始海盗舰队位于 `pirate_track_index = 0`。
   - 每次 `roll_dice` 后、**在产资源与掷 7 之前**：
     1. 令 `steps = min(d1, d2)`，海盗舰队顺时针前进：`pirate_track_index = (pirate_track_index + steps) % len(pirate_track)`，`pirate_tile_id = pirate_track[pirate_track_index]`，写 `pirate_fleet_moved` 日志。
     2. **海岸袭击判定**：检查 `pirate_tile_id` 的 6 个顶点和 6 条边，找出所有在该格相邻拥有**建筑（村庄/城市）或船只**的玩家（按 `player_order` 遍历）；对每位被袭玩家：
        - 计算其当前战舰总数 `w = sum(1 for eid in self.warships if self.ships.get(eid) == pid)`，海盗战力 `p_str = steps`（即 `min(d1, d2)`）。
        - 若 `w > p_str`：成功击退！无损失（记 `pirate_raid_repelled`）。
        - 若 `w == p_str`：势均力敌，平安无事（记 `pirate_raid_draw`）。
        - 若 `w < p_str`：被劫掠！随机弃掉 `loss = min(player.hand_size, 2 if has_adjacent_city else 1)` 张资源归还银行（记 `pirate_raid_lost`）。
3. **掷出 7 的简化官方规则（无强盗）**：
   - 手牌 > 7 张照常进入 `Phase.DISCARD` 弃一半；
   - 弃牌结束后**不进 `ROBBER_MOVE`**，若存在至少 1 名有手牌对手，直接进入 `Phase.ROBBER_STEAL`（1 名则自动偷 1 张，多名则由行动者从任意有手牌对手中选 1 名随机偷 1 张，写 `seven_stole` 日志），随即回到 `Phase.MAIN`。
4. **骑士卡改装战舰（Warships）**：
   - 在 `seafarers_pirates` 中，打出 `knight` 发展卡**不再移动强盗/海盗**，而是将己方航线中最靠近海岸起点的 1 艘普通船升级为**战舰**（加入 `self.warships: Set[int]`，写 `ship_upgraded_warship` 日志）。
   - 前置校验：玩家至少拥有 1 艘尚未升级为战舰的普通船，才能打出骑士卡（`projection.py` 的 `_playable_dev_cards` 同步校验）。
   - 战舰特性：属于航线组成部分，**永久禁止移动**（`legal_movable_ships` 排除 `warships`）。
5. **单一不分支航线与开局限制**：
   - 开局 2 村建在东侧主岛（`island_id == 0`），建议至少 1 村靠西海岸以出海。
   - **单一航线约束（可选严格对齐官方）**：`legal_ship_edges` 在本剧本中禁止分叉（己方每个顶点上相邻己方船数 ≤ 2，且每名玩家只维持 1 条连向己方颜色海盗要塞的航线；要塞被攻克后解除限制）。
   - 海盗要塞顶点在攻克前禁止任何玩家建村；每名玩家只能攻击并攻克**归属自己**的海盗要塞（`fortress["owner_id"] == player_id`）。
6. **攻克海盗要塞（`attack_fortress(player_id)`）**：
   - 条件：`Phase.MAIN`、本回合尚未攻城（`fortress_attacked_this_turn == False`）、己方要塞未攻克、且己方船只已连到己方要塞顶点 `fortress["vertex_id"]`。
   - 结算：置 `fortress_attacked_this_turn = True`，掷 1 枚 6 面骰 `roll = rng.randint(1, 6)`，统计己方战舰数 `w`：
     - `w > roll`：**攻城大胜！** `fortress["layers"] -= 1`（初始 3 层）。若 `layers == 0`：标记 `conquered = True`，该要塞顶点立即转化为该玩家的 1 座**普通村庄**（若 `settlements_left > 0` 则扣 1，否则免费赠村以防卡死），计 +1 公开分且此后可升级城市并正常产资源，立刻检查双重胜利条件！
     - `w == roll`：**平局！** 移除紧贴要塞的 1 艘己方船（若为战舰同步移出 `warships`，`ships_left += 1`）。
     - `w < roll`：**攻城战败！** 移除最靠近要塞的最多 2 艘己方船（依次从要塞端往回拆，退回 `ships_left`）。

#### 数学验证 48 格精确坐标模板
- **东侧主岛（14 格，`island_id = 0`）**：
  - `(4,-2),(5,-2),(6,-2), (3,-1),(4,-1),(5,-1),(6,-1), (3,0),(4,0),(5,0), (3,1),(4,1), (2,2),(3,2)`
  - 地形（14 格，无沙漠）：`forest ×3, pasture ×3, fields ×3, hills ×3, mountains ×2`，数字片 `[2, 3, 4, 4, 5, 5, 6, 6, 8, 8, 9, 9, 10, 11]`；8 个港口沿东主岛外缘分布。
- **西侧海盗岛（4 格，`island_id = 1`）**：`(0,0), (1,0), (-1,1), (0,1)`
  - 地形：`desert ×2`（`(0,0), (-1,1)`）+ `gold ×1`（`(1,0)`，数字 6）+ `mountains ×1`（`(0,1)`，数字 8）。
  - **4 个海盗要塞顶点**：沿 `(1,0)` 与 `(0,1)` 面向海盗环道的外缘选取 4 个互不相邻（满足距离规则！）的海岸顶点，按入座顺序每人绑定 1 座（`layers = 3`）。
- **10 格数学验证顺时针闭合海盗环道 `PIRATE_TRACK_COORDS`**：
  - `[(-1,0), (0,-1), (1,-1), (2,-1), (2,0), (1,1), (0,2), (-1,2), (-2,2), (-2,1)]`（已校验每步严格 1 格相邻、首尾闭合、且与东主岛西岸接壤）。
- **海洋格（30 格）**：`SEAFARERS_FRAME_48` 其余 30 格（含以上 10 格环道）。

---

### 4.2 剧本 8：《卡坦岛的奇观》（`seafarers_wonders`）

#### 官方规则与边界裁定
1. **双重获胜条件（回合内满足任一即胜）**：
   - **条件 A（奇观竣工）**：率先将自己认领的奇观建造至 **第 4 级（`level == 4`）**，立即获胜！
   - **条件 B（10 分 + 奇观领先）**：总胜利分达到 **≥ 10 分** **且** 己方奇观等级 **严格高于所有其他玩家**（`my_level > max(other_levels)`，注意若有人并列最高等级则暂不获胜，继续游戏！）。
2. **外岛开拓奖励（+1 公开分）**：
   - 开局 2 村建在主大陆（`island_id == 0`）；首次在两座外岛（`island_id ∈ {1, 2}`）建村各获 **+1 永久公开胜利分**（官方奇观剧本为 +1 分而非 +2 分！）。
3. **官方 5 大奇观完整数据表（全局唯一认领，每人最多认领 1 座，认领后不可更换）**：

| 奇观 ID | 中文名 | 认领前置条件（必须满足才可认领并建第 1 级） | 每级资源消耗（1→2→3→4 级相同） |
| :--- | :--- | :--- | :--- |
| `great_bridge` | **跨海大桥** | 在海峡指定顶点集 `strait_vertices` 建有己方村庄或城市 | `3 木 + 1 麦 + 1 羊` |
| `great_wall` | **卡坦长城** | 在荒地边缘指定顶点集 `wasteland_vertices` 建有己方村庄或城市 | `3 砖 + 1 木 + 1 麦` |
| `monument` | **航海纪念碑** | 拥有至少 1 座**位于港口**的己方城市 **且** 己方最长连续路线 ≥ 5 | `3 麦 + 2 矿` |
| `cathedral` | **大教堂** | 拥有至少 1 座己方城市 **且** 当前总分（含暗分卡）≥ 6 分 | `1 砖 + 1 木 + 3 矿` |
| `theater` | **大剧院** | 拥有至少 2 座己方城市 | `1 砖 + 1 木 + 3 羊` |

4. **奇观建造操作（`build_wonder(player_id, wonder_id)`，统一单接口极简设计！）**：
   - 玩家在 `Phase.MAIN` 调用 `build_wonder(player_id, wonder_id)`：
     - 若玩家尚未认领奇观：校验 `wonder_id` 无人认领、满足该奇观前置条件、且能支付该奇观 1 级资源 → 扣款、绑定 `wonders[wonder_id]["owner_id"] = player_id`、升至 `level = 1`！
     - 若玩家已认领 `wonder_id`：校验 `level < 4` 且能支付 1 级资源 → 扣款、`level += 1`！（同一回合资源充足可连建多级，不占发展卡次数）。
     - 每次升级写 `wonder_built` 日志并立刻检查双重获胜条件！
   - **关键官方边界**：一旦玩家认领并建起第 1 级奇观，即使后续最长路线被对手截断（如纪念碑），**已认领的奇观不会被剥夺**，后续 2–4 级只需支付资源即可继续建造！

#### 数学验证 48 格精确坐标模板
- **主大陆（18 格，`island_id = 0`）**：
  - `(1,-2),(2,-2),(3,-2), (0,-1),(1,-1),(2,-1),(3,-1), (0,0),(1,0),(2,0),(3,0), (-1,1),(0,1),(1,1),(2,1), (-1,2),(0,2),(1,2)`
  - 含 **2 格荒地（`terrain = "desert"`, `is_wasteland = True`）**：`(-1,1), (-1,2)`（不产资源，其全部陆地顶点自动组成 `wasteland_vertices` 供长城前置！）。
  - **海峡指定顶点 `strait_vertices`**：主大陆东北部 `(3,-2), (3,-1)` 面向海峡海洋 `(4,-2), (4,-1)` 的海岸顶点，以及外岛 1 `(5,-2), (5,-1)` 面向海峡的海岸顶点。
  - 主大陆其余 16 格产资源地形：`forest ×4, pasture ×3, fields ×3, hills ×3, mountains ×3`，数字片（16 枚）：`[2, 3, 3, 4, 4, 5, 5, 6, 6, 8, 8, 9, 9, 10, 11, 12]`（红数不相邻）；8 个港口沿主大陆海岸放置。
- **外岛 1（东北，3 格，`island_id = 1`）**：`(5,-2), (6,-2), (5,-1)`（含 1 金河 + 1 山脉 + 1 丘陵）。
- **外岛 2（东南，3 格，`island_id = 2`）**：`(4,1), (5,1), (4,2)`（含 1 金河 + 1 森林 + 1 麦田）。
  - 2 座外岛共 6 格数字片：`[4, 5, 6, 8, 9, 10]`（红数不相邻、金河不配双红）。
- **海洋格（24 格）**：`SEAFARERS_FRAME_48` 其余 24 格；强盗始于荒地 `(-1, 1)`，海盗始于 `(4, 0)`。

---

## 五、后端架构、协议与 AI / 托管扩展规范

### 5.1 枚举与配置扩展（零回归）
- `GameConfig` 新增 3 个带默认值的开关（全部原有模式默认 `True/False` 不变）：
  - `use_longest_road: bool = True`（`seafarers_cloth`、`seafarers_pirates` 置 `False`）
  - `use_largest_army: bool = True`（`seafarers_pirates` 置 `False`）
  - `use_robber: bool = True`（`seafarers_pirates` 置 `False`）
- `Phase` 枚举**仅新增 1 个阶段**：
  - `PLACE_HARBOR = "PLACE_HARBOR"`（《遗忘的部族》领取可搬运港口后立即放置；其他模式永不进入）。
- `PlayerState` 新增轻量字段（均带 0/空默认值）：
  - `starting_island_ids: Set[int]`（《四岛群岛》记录初始岛）
  - `cloth: int = 0`（《卡坦岛的布匹》布匹数）
  - `conquered_fortress: bool = False`（《海盗群岛》攻克标记）
  - `wonder_id: Optional[str] = None`、`wonder_level: int = 0`（《卡坦岛的奇观》进度）
- `Board` / `Tile` 新增可选元数据（在 `board.to_dict()` 中仅当非空时或以空字典/空列表输出，不影响旧前端）：
  - `Tile.buildable: bool = True`、`Tile.is_wasteland: bool = False`
  - `Board.tribe_gifts: Dict[int, Dict[str, Any]]`
  - `Board.villages: Dict[int, Dict[str, Any]]`
  - `Board.pirate_track: List[int]`（有序 `tile_id` 列表）
  - `Board.pirate_fortresses: Dict[int, Dict[str, Any]]`（按 `vertex_id` 索引）
  - `Board.strait_vertices: List[int]`、`Board.wasteland_vertices: List[int]`

### 5.2 新增动作协议（`catan/room.py` `handle_action`）
| 动作名 `action` | 载荷 `payload` | 适用剧本 | 后端处理方法 |
| :--- | :--- | :--- | :--- |
| `place_tribe_harbor` | `{"edge_id": int}` | `seafarers_tribe` | `g.place_tribe_harbor(player_id, int(payload["edge_id"]))` |
| `attack_fortress` | `{}` | `seafarers_pirates` | `g.attack_fortress(player_id)` |
| `build_wonder` | `{"wonder_id": str}` | `seafarers_wonders` | `g.build_wonder(player_id, str(payload["wonder_id"]))` |

### 5.3 `projection.py` 扩展字段
- `legal_actions` 仅追加可选键（旧前端安全忽略）：
  - `harbor_placement_edges: List[int]`（`Phase.PLACE_HARBOR` 时返回合法海岸边）
  - `can_attack_fortress: bool`（`seafarers_pirates` `MAIN` 阶段可攻城时为 `True`）
  - `buildable_wonders: List[str]`（`seafarers_wonders` `MAIN` 阶段当前可认领或可升级的奇观 ID 列表）
- `snapshot` 追加公开场景状态：
  - `pending_harbor_type: Optional[str]`
  - `warships: List[int]`（已升级为战舰的 `edge_id` 列表）
  - `fortresses: Dict[str, Any]`（`{vid: {owner_id, color, layers, conquered}}`）
  - `wonders: Dict[str, Any]`（`{wonder_id: {owner_id, level, cost, prereq_met_for_viewer}}`）
  - 玩家公开字段追加 `cloth`, `conquered_fortress`, `wonder_id`, `wonder_level`。

### 5.4 AI 与房间托管防死锁规范（`catan/ai.py` + `catan/room.py`）
- **房间极简托管 `_run_minimal_autopilot_step`**：
  - `Phase.PLACE_HARBOR`：随机选取 `legal_harbor_placement_edges(active_id)[0]` 调用 `place_tribe_harbor`，绝不死锁。
- **启发式 AI（`catan/ai.py`）**：
  - `seafarers_four_islands` / `seafarers_desert`：复用外岛登陆高权重（对 `iid not in starting_island_ids` 且未领奖岛屿加 +14 分，沙漠外带同样走陆路/海路高权重）。
  - `seafarers_tribe`：`_score_ship_edge` 对存在未领 `tribe_gifts[eid]` 的边给高优先级（港口 +15、VP +13、发展卡 +10）；进入 `Phase.PLACE_HARBOR` 时优先选择邻接己方高产资源的海岸边安放港口。
  - `seafarers_cloth`：`_score_ship_edge` 对连向未连线且 `cloth_left > 0` 的土著村庄给 +14 分。
  - `seafarers_pirates`：买发展卡权重提升（尽快攒骑士改战舰）；手握骑士且有普通船立即升级战舰；`legal_ship_edges` 沿最短海路直奔己方海盗要塞；当 `can_attack_fortress` 且 `warships >= 3`（或 `layers == 1 and warships >= 2`）时主动调用 `attack_fortress`。
  - `seafarers_wonders`：`MAIN` 阶段若 `buildable_wonders` 非空，优先调用 `build_wonder` 推进奇观至 4 级；前期优先满足易达成奇观（如大桥/长城/大教堂）前置条件。

---

## 六、前端 UI 与 SVG 渲染规范

1. **大厅模式选择升级（`web/index.html` + `web/js/app.js` + `web/styles.css`）**：
   - 保持「基础模式（2 项）」与「航海家剧本（8 项）」清晰分组或可滚动紧凑卡片网格（桌面 2 列、移动端 2 列紧凑模式），每个剧本复用已有 4 张或新增轻量 WebP 预览图，展示默认目标分、人数与 2 行规则导览。
2. **SVG 增量图层渲染（`web/js/board_svg.js`，零重绘、零 60fps 动画）**：
   - **《四岛》/《穿越沙漠》**：零新图层，直接复用现有多岛海岸线 + 外岛 `+2 VP` 徽章（仅将徽章过滤条件由 `island_id >= 1` 泛化为 `island_id not in viewer.starting_island_ids`）。
   - **《遗忘的部族》**：在 `hotspots` 下方增量绘制 `tribe_gifts` 边徽章（金色 `+1 VP` 圆牌 / 发展卡小图标 / 港口锚徽章），领取后立刻隐藏；`Phase.PLACE_HARBOR` 时高亮合法海岸边，点击确认安放港口并立即调用 `boardView` 增量补画新港口！
   - **《卡坦岛的布匹》**：在 8 个土著村庄顶点渲染深蓝布匹数字徽章（上方点数 + 下方剩余布匹 `×5` 胶囊）；玩家卡片与桌面左侧 HUD 显示布匹数 `🧶 N（+M分）`；隐藏最长路线锦旗。
   - **《海盗群岛》**：
     - 10 格海盗环道海洋格绘制淡金虚线航迹箭头；
     - 己方船只若在 `game.warships` 中，叠加小型红金盾牌/双帆徽标以直观区分战舰与商船；
     - 海盗要塞顶点渲染带玩家颜色旗帜与血层数（`🛡×3`）的要塞图标；当 `can_attack_fortress` 为真时在底栏显示醒目红色 **「⚔ 攻打海盗要塞」** 按钮！
   - **《卡坦岛的奇观》**：
     - 荒地格渲染深褐裂纹标识，海峡顶点渲染淡紫桥梁标记；
     - 右上角工具栏/底栏新增 **「🏛 奇观进度」** 按钮，点击弹出羊皮纸奇观面板（展示 5 座奇观前置状态、4 级进度条、每级造价及一键「认领 / 升级」按钮），并在玩家卡片显示 `🏛 Lv.2/4` 徽章。

---

## 七、三阶段实施拆分与测试矩阵（24 项新增用例）

- **PR 1（`seafarers_four_islands` + `seafarers_desert`）**：
  - 改动文件：`catan/board.py`、`catan/rules.py`、`catan/projection.py`、`catan/ai.py`、`web/index.html`、`web/js/app.js`、`web/js/board_svg.js`、`web/styles.css`、`tests/test_seafarers_scenarios.py`。
  - 测试覆盖（6 项）：四岛拓扑与 4 岛不相邻校验、自由开局 `starting_island_ids` 差异化 +2 VP、穿越沙漠隔离带拓扑与开局禁落外带边缘、陆路穿沙漠与海路绕岛均可领 +2 VP、AI 完局冒烟、既有 54 项零回归。
- **PR 2（`seafarers_tribe` + `seafarers_cloth`）**：
  - 改动文件：`catan/board.py`、`catan/rules.py`、`catan/projection.py`、`catan/room.py`、`catan/ai.py`、`web/index.html`、`web/js/app.js`、`web/js/board_svg.js`、`web/styles.css`、`tests/test_seafarers_scenarios.py`。
  - 测试覆盖（9 项）：部族地图拓扑与禁建村校验、船只领取 VP/发展卡（含当回合锁与 VP 卡即胜）、领取港口进入 `PLACE_HARBOR` 动态新增港口并生效、无空海岸建筑边时港口作废防死锁、托管在 `PLACE_HARBOR` 防死锁、布匹地图与禁用最长路、首次连线领布与掷骰顺位分布、2 匹=1 分与 ≤3 村枯竭终局、海盗劫布与 AI 冒烟。
- **PR 3（`seafarers_pirates` + `seafarers_wonders`）**：
  - 改动文件：`catan/board.py`、`catan/rules.py`、`catan/projection.py`、`catan/room.py`、`catan/ai.py`、`web/index.html`、`web/js/app.js`、`web/js/board_svg.js`、`web/js/modals.js`、`web/styles.css`、`tests/test_seafarers_scenarios.py`。
  - 测试覆盖（9 项）：海盗环道 10 格闭合校验与小骰巡航袭击（胜/平/负弃牌）、无强盗掷 7 直接偷牌、骑士卡升级最靠起点船为不可移战舰、单一航线约束与攻城（胜削层/平拆1船/负拆2船/0层变村）、双重获胜条件（10 分未破要塞不胜、破要塞+10 分即胜）、奇观 5 项前置校验与唯一认领、奇观认领后断路不剥夺、4 级竣工即胜与 10 分严格领先奇观等级即胜（平级不胜）、两剧本 AI 完局冒烟与全量回归。
