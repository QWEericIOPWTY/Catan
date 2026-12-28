# 卡坦岛《航海家》（CATAN: Seafarers）游戏规则与前后端标准文档（V2 定稿）

- **适用项目**：`D:\Desktop\catan`（零依赖 Python 规则引擎 + HTTP/SSE 联机服务 + SVG Web 前端）
- **覆盖剧本**：
  - 阶段 1：`seafarers_shores` — **《新海岸》（Heading for New Shores）**
  - 阶段 2：`seafarers_fog` — **《迷雾岛》（The Fog Islands）**
- **兼容性红线**：现有 `standard`（标准局 10 分）与 `1v1_fast`（1v1 极速局 15 分）保持 **100% 行为不变、UI 布局不变、既有 `tests/` 全部测试零回归**。
- **移动端低功耗红线**：严禁 60fps 持续 SVG 动画、严禁 `feGaussianBlur`/`feDropShadow`、移动端维持 `backdrop-filter: none` 与平移/捏合 rAF 帧合并。

---

## 第一部分：官方规则完整规范（含边界裁定）

《航海家》完整沿用卡坦岛基础版回合流程（`PRE_ROLL` 掷骰产资源 → `MAIN` 交易/建造/打发展卡 → 结束回合），在其上叠加 **船只与移船、金河地块、海盗船、混合最长路线、剧本计分/迷雾探索** 五组规则。

### 1. 船只建造与连接规则（Ships）

1. **造价与上限**
   - 每艘船消耗：**1 木材（`wood`）+ 1 羊毛（`sheep`）**（`BUILD_COSTS["ship"] = {"wood": 1, "sheep": 1}`）。
   - 每位玩家棋子上限：**15 艘**（`ships_left = 15`，独立于 `roads_left = 15`）。
2. **合法放置边类型（`board.edge_kind(edge_id)`）**
   - 所有棋盘边按其相邻的 1–2 个地块动态分类为四类（《迷雾岛》翻牌后实时重算）：
     - `land`：两侧均为已翻开陆地（非 `sea`、非 `fog`）— **仅允许修路，禁止造船**。
     - `land_fog`：一侧为已翻开陆地、一侧为未翻开 `fog` — **仅允许修路，禁止造船**（官方防非法拓扑裁定：若 `fog` 翻出陆地成 `land` 或翻出海洋成 `coastal`，道路永远合法；严禁放船，避免翻出陆地后出现“陆-陆边停船”非法状态）。
     - `coastal`：一侧为已翻开陆地、另一侧为 `sea` 或棋盘外海 — **允许修路或造船，但同一条边不可同时放路和船**。
     - `sea`：两侧均为 `sea`/棋盘外海，或一侧为 `sea`/棋盘外海且另一侧为 `fog`（`sea-fog` 边）— **仅允许造船，禁止修路**（若 `fog` 翻出陆地成 `coastal` 或翻出海洋成 `sea`，船只永远合法）。
3. **拓扑连接要求**
   - 新造船只必须连接到己方现有的 **村庄、城市或船只**，**不能直接连在己方道路末端**。
   - 陆路与海路只能通过交点上的 **己方村庄或城市** 相互转换（例：道路修到海岸空顶点后，必须先在该顶点建村，才能从该顶点向海面造船）。
   - 与道路相同，船只不可穿过**对手的村庄或城市**继续延伸。
   - 禁止在**海盗船当前所在海洋地块**（`pirate_tile_id`）的 6 条边上建造新船。
   - **建村顶点约束补充**：常规建村（`setup=False`）允许连接到己方 `roads` **或** `ships`，但目标顶点必须**至少邻接 1 块已翻开陆地格**（严禁在纯海洋顶点上建村）。
4. **开局海岸落船（Starting with a Ship）**
   - 开局阶段（`SETUP_ROUND_1_ROAD` / `SETUP_ROUND_2_ROAD`），若刚放置的初始村庄位于海岸顶点（至少邻接 1 条 `sea` 或 `coastal` 边），玩家可自由选择在相邻 `land`/`land_fog`/`coastal` 边放置 **1 条道路**，或在相邻 `sea`/`coastal` 边放置 **1 艘船**。
5. **发展卡《道路建设》（Road Building）兼容**
   - 打出《道路建设》卡的前置条件（`rules.py` 与 `projection.py`）：`(roads_left > 0 and legal_road_edges) or (ships_left > 0 and legal_ship_edges)`；剩余段数 `road_building_remaining = min(2, roads_left + ships_left)`。
   - 免费放置的 2 段可以是：**2 条路**、**2 艘船**，或 **1 条路 + 1 艘船**，两段之间禁止插入建造村庄或交易。
   - 放完第 1 段后，仅当 `road_building_remaining <= 0` 或（`not legal_road_edges` 且 `not legal_ship_edges`）时才提前结束 `ROAD_BUILDING`。

### 2. 开放/闭合航线与移船规则（Moving Ships）

玩家在自己回合的 `MAIN` 阶段可**免费移动最多 1 艘船**（`ship_moved_this_turn`），且必须同时满足以下 **全部 5 条官方限制**：

1. **当回合新造不可移**：不能移动本回合刚刚建造的船（`edge_id in ships_built_this_turn`）。
2. **必须位于开放航线末端（Open End）**：被移船只 `eid = (u, v)` 的两个端点中，至少有一端**无己方建筑**且在己方船图 `G_ship` 中的度严格为 **1**（不含无建筑纯环特例，保证移走 `eid` 绝不会拆散剩余船路连通性）。
3. **闭合航线永久锁死（Closed Shipping Route）**：
   - 定义：任何连接了 **两座不同己方建筑（村庄/城市）** 的连续船只路径称为闭合航线。
   - **官方 FAQ 关键裁定**：凡属于闭合航线的船只**永久禁止移动**——即使移动后两座建筑之间仍有其他船路相连，或者**即使对手中途在航线上插建村庄打断了连接**，原本连接两座己方建筑的船链仍视作闭合不可移动。因此判定闭合的船图 `G_ship` **不删除对手建筑顶点**。
4. **海盗船封锁**：不能将船从 `pirate_tile_id` 周边 6 条边移走，也不能将船移动到 `pirate_tile_id` 周边 6 条边。
5. **目标位置残余图合法性与最长路线结算**：
   - **残余图校验**：临时移除 `from_edge_id` 后得到 `ships' = ships - {from_edge_id}`，目标边 `to_edge_id` 必须满足：
     - `to_edge_id != from_edge_id`；
     - `to_edge_id` 在 `ships'` 上满足全部常规造船合法性（含 `edge_kind in ("sea", "coastal")`、非海盗边、**受对手建筑阻断**、且连接到 `ships'` 上己方建筑或己方船只，绝不能连回刚被 `from_edge_id` 腾空的孤立端点）。
   - **最长路线保牌裁定**：移船过程中**不会**因“拿起船瞬间短了 1 段”而丢掉最长贸易路线；系统在船只落定 `to_edge_id` 后统一重算所有玩家最长路线并结算归属，再检查行动者是否达标获胜。

### 3. 最长贸易路线（Longest Route，+2 胜利分）

- 基础版的“最长道路”升级为“最长贸易路线”，道路与船只共同计数，率先达到 **5 段及以上** 者获得 +2 胜利分。
- **核心连接约束**：道路边与船只边如果在某个海岸顶点相遇，**只有当该顶点存在己方村庄或城市时，才允许从道路无缝切换到船只**（反之亦然）；如果交点为空或为对手建筑，则路与船视作两条独立路线，不可合并计数。
- 对手建筑阻断、边简单路径（Longest Trail，允许环+尾）及断路平局保牌规则与基础版完全一致。

### 4. 金河地块（Gold Fields）与有限银行防死锁裁定

- **产出规则**：掷出金河地块上的数字（且该地块未被陆地强盗占据）时，相邻每座 **村庄** 可从银行**任选 1 张**任意资源，每座 **城市** 可**任选 2 张**（可为任意组合）。
- **多人并行触发与防死锁（有限银行模式）**：
  - 同一次掷骰有多名玩家触发金河产出时，先完成普通资源 `_distribute_production` 结算，再统计各玩家金河应选张数写入 `pending_gold_picks`；在有限银行（`infinite_bank = False`）模式下，立即按当前银行总余量 `bank_total = sum(bank.values())` 裁剪 `pending_gold_picks[pid] = min(picks, bank_total)`，移除 `<= 0` 的条目；若非空则进入 `Phase.GOLD_PICK`。
  - 玩家提交 `pick_gold_resources` 时，校验所选总张数严格等于当前 `pending_gold_picks[pid]` 且每种资源 `<= bank[res]`；扣减银行库存并移除该玩家后，**立即用最新 `bank_total` 重新裁剪所有尚未选牌玩家的 `pending_gold_picks[other]`**，将裁剪后 `<= 0` 的玩家自动移出队列（写一条 `gold_skipped_empty_bank` 日志），队列清空后立即恢复 `_phase_after_gold_pick`。
  - 由此在任何并发顺序与银行缺货场景下 **100% 零死锁**。
- **与 `ROAD_BUILDING` / `PRE_ROLL` / 胜利判定的优先级**：
  - 每次落子（造路/造船/移船）后按严格顺序执行：1) 迷雾翻牌（先发固定资源、累加金河次数） → 2) 重算最长路线 → 3) 检查 `_check_active_victory()`（若已胜直接 `GAME_OVER`，不再进 `GOLD_PICK`） → 4) 若产生金河自选次数且 `bank_total > 0`（或无限银行），保存 `_phase_after_gold_pick` 后进入 `GOLD_PICK`。
  - 其中在 `ROAD_BUILDING` 阶段翻出金河时：若仍有剩余段数且存在合法路/船边，`_phase_after_gold_pick = Phase.ROAD_BUILDING`；若已是最后一段（或无更多合法边），先清零 `road_building_remaining = 0` 并令 `_phase_after_gold_pick = self.road_building_return_phase`（可能是 `PRE_ROLL` 或 `MAIN`，绝不跳过掷骰！）。

### 5. 海盗船（The Pirate）规则

- **触发时机**：掷出 **7**（先完成 `DISCARD`）或打出 **骑士卡（`knight`）** 进入 `ROBBER_MOVE` 时，行动者可**二选一**：
  - **移动陆地强盗（`move_robber`）**：移至另一块已翻开陆地格（`terrain not in ("sea", "fog")` 且 `tile.id != robber_tile_id`），从相邻建筑的 1 名对手随机抢 1 张资源；或
  - **移动海盗船（`move_pirate`）**：移至另一块已翻开海洋格（`terrain == "sea"` 且 `tile.id != pirate_tile_id`），从该海域 6 条边上拥有船只的 1 名对手随机抢 1 张资源。
- **抢牌上限**：即使同一对手在海盗海域周边有多艘船，也只能随机抢走 **1 张**资源。
- **封锁范围**：海盗船停留期间，该海洋地块的 6 条边**禁止造新船、禁止移走相邻船**；**不阻止**港口贸易、**不阻止**相邻陆地建村/升级/修路。
- **友善强盗兼容（`friendly_robber = True`）与无沙漠回退**：
  - 友善强盗同样适用于海盗船：不可将海盗船放到邻接“公共胜利分 `< 3` 且在该海域边有船”的对手海域（除非无其他合法海域），且不可抢夺公共胜利分 `< 3` 的对手。
  - 无沙漠地图（3/2 人《新海岸》及《迷雾岛》）中，若所有陆地均受友善强盗保护，`legal_robber_tiles` 依次回退至：① 有沙漠则选沙漠（若未在沙漠）→ ② 无对手建筑的陆地格 → ③ 返回空列表。`_enter_robber_move` 仅当 `not legal_robber_tiles and not legal_pirate_tiles` 时才记录 `robber_skipped` 并恢复 `robber_return_phase`。

### 6. 剧本 1：《新海岸》（Heading for New Shores）— 精确模板与规则

- **获胜条件**：回合内率先达到 **14 胜利分**（可在房间配置微调）。
- **开局限制**：所有初始 2 座村庄及初始道路/船只**必须建在主岛（`island_id == 0`）**，不可直接落在外岛。
- **外岛开拓奖励（+2 永久公开分）**：
  - 首次在某座外岛（`island_id >= 1`）建造村庄时立即获得 **+2 永久胜利分**（计入 `player.bonus_vp`、`public_vp`、`total_vp` 与 `score_breakdown()`）。
  - 每座外岛每位玩家限领一次（记录在 `player.island_bonus_ids`）；不同玩家首次登同一外岛各自可获 +2 分。
- **经过拓扑验证的精确 `(q, r)` 地图模板**：
  1. **4 人局标准全图（42 格，6 行 `r ∈ [-2, 3]`，宽高比 `1.55`）**：
     - **主岛（19 格，`island_id = 0`）**：标准 19 格六边形 `{(q, r) | r ∈ [-2,2], q ∈ [-2,2], |q+r| ≤ 2}`；地形为标准 19 格配比（森林 4、牧场 4、麦田 4、丘陵 3、山脉 3、沙漠 1），数字片为标准 18 枚官方螺旋放号；**9 个港口**（5 专港 + 4 个 3:1）沿主岛外围 30 条海岸边均匀不重叠放置。
     - **3 座外岛（9 格，`island_id = 1, 2, 3`）**：
       - 外岛 1（东北，3 格）：`(4,-2), (5,-2), (4,-1)`
       - 外岛 2（正东，3 格）：`(5,0), (4,1), (5,1)`
       - 外岛 3（东南，3 格）：`(2,2), (1,3), (2,3)`
       - 地形配比（9 格）：`gold ×2, hills ×2, mountains ×2, fields ×1, pasture ×1, forest ×1`（随机分配且 2 块金河不相邻）。
       - **精确数字片（9 枚）**：`[2, 3, 4, 5, 6, 8, 9, 10, 11]`（红数 `6, 8` 互不相邻，且最多 1 块金河可配红数，不出现双红金河）。
     - **海洋（14 格）**：`(3,-2), (3,-1), (5,-1), (3,0), (4,0), (2,1), (3,1), (1,2), (3,2), (4,2), (-2,3), (-1,3), (0,3), (3,3)`。
     - **初始强盗/海盗**：强盗始于主岛沙漠；海盗始于外海格 `(3, 0)`。
  2. **3 人 / 2 人紧凑全图（35 格，6 行 `r ∈ [-2, 3]`，宽高比 `1.37`）**：
     - **主岛（14 格，`island_id = 0`，无沙漠）**：`(0,-2),(1,-2),(2,-2), (-1,-1),(0,-1),(1,-1),(2,-1), (-1,0),(0,0),(1,0),(2,0), (-1,1),(0,1),(1,1)`；地形配比：牧场 4、森林 3、麦田 3、丘陵 2、山脉 2；**主岛数字片（14 枚）**：`[2, 3, 4, 4, 5, 5, 6, 6, 8, 8, 9, 9, 10, 11]`（红数 6/8 互不相邻）；**8 个港口**（5 专港 + 3 个 3:1）沿主岛外围 26 条海岸边均匀不重叠放置。
     - **3 座外岛（8 格，`island_id = 1, 2, 3`）**：
       - 外岛 1（东北，3 格）：`(4,-2), (5,-2), (4,-1)`
       - 外岛 2（正东，3 格）：`(5,0), (4,1), (4,2)`
       - 外岛 3（正南，2 格）：`(0,3), (1,3)`
       - 地形配比（8 格）：`gold ×2, hills ×2, mountains ×2, fields ×1, forest ×1`（2 块金河不相邻）。
       - **精确数字片（8 枚）**：`[3, 4, 5, 6, 8, 9, 10, 12]`（红数 6/8 不相邻，金河不配双红）。
     - **海洋（13 格）**：`(3,-2), (3,-1), (5,-1), (3,0), (4,0), (2,1), (3,1), (-1,2), (0,2), (1,2), (2,2), (3,2), (2,3)`。
     - **初始强盗/海盗**：强盗始于主岛外侧或 `None`（棋盘外，首次掷 7 / 打骑士时入场）；海盗始于 `(3, 0)`。

### 7. 剧本 2：《迷雾岛》（The Fog Islands）— 精确模板与规则

- **获胜条件**：回合内率先达到 **12 胜利分**（**无**外岛 +2 分奖励）。
- **经过拓扑验证的精确 42 格 `(q, r)` 地图模板（2/3/4 人通用，6 行 `r ∈ [-2, 3]`，宽高比 `1.73`）**：
  - **两座已知起始岛（共 16 格，均标为 `island_id = 0` 供开局建村）**：
    - 西北起始岛（8 格）：`(0,-2),(1,-2), (-1,-1),(0,-1),(1,-1), (-2,0),(-1,0),(0,0)`
    - 东南起始岛（8 格）：`(5,0),(6,0), (4,1),(5,1),(6,1), (3,2),(4,2),(5,2)`
    - 起始岛地形（16 格，无沙漠）：`forest ×4, pasture ×3, fields ×3, hills ×3, mountains ×3`；数字片（16 枚）：`[2, 3, 3, 4, 4, 5, 5, 6, 6, 8, 8, 9, 9, 10, 11, 12]`（两岛各自红数 6/8 不相邻）；**8 个港口**（5 专港 + 3 个 3:1）沿两座起始岛面向海洋/外缘的海岸边均匀不重叠放置（不邻接任何迷雾格）。
  - **海洋隔离带（14 格，`terrain = "sea"`，严格隔开起始岛与全部迷雾格，开局零 `land-fog` 边）**：
    - `(2,-2),(5,-2), (2,-1),(5,-1),(6,-1), (1,0),(4,0), (-1,1),(0,1),(3,1), (-1,2),(2,2), (2,3),(3,3)`
  - **中央迷雾区（12 格，开局 `terrain = "fog"`, `number = None`, `is_fog = True`, `island_id = None`）**：
    - `(3,-2),(4,-2), (3,-1),(4,-1), (2,0),(3,0), (1,1),(2,1), (0,2),(1,2), (0,3),(1,3)`
  - **服务端私有迷雾牌堆**：
    - `_fog_terrain_deck`（12 张洗牌）：`gold ×2, sea ×4, forest ×1, hills ×2, mountains ×2, pasture ×1`（共 8 陆地 + 4 海洋）。
    - `_fog_number_deck`（8 枚洗牌）：`[3, 4, 5, 6, 8, 9, 10, 11]`；翻出陆地弹出数字时，若栈顶为 `6/8` 且邻接已有 `6/8`，优先与堆内下一枚非红数交换一次以尽量避免红数相邻。
  - **初始强盗/海盗**：陆地强盗始于 `None`（棋盘外，首次掷 7 / 打骑士时移入任意合法陆地）；海盗船始于 `(1, 0)`。
- **翻牌触发与多格顺序结算（Discovery）**：
  - 每次 `build_road` / `build_ship` / `move_ship` / `place_road_building_*` 落位后，扫描目标边两个端点邻接的所有 `is_fog == True` 地块（按 `tile.id` 升序逐块结算）：
    1. 从 `_fog_terrain_deck` 弹出地形写入 `tile.terrain`，置 `tile.is_fog = False`。
    2. 若为普通产资源陆地（非 `sea`/`desert`/`gold`）：弹出 1 枚数字写入 `tile.number`，立即调用 `_give_from_bank(player, res, 1)` 发放 1 张免费资源（银行空则得 0 张），记录 `fog_revealed`。
    3. 若为 `gold`：弹出 1 枚数字写入 `tile.number`，将本次翻牌金河累计次数 `fog_gold_picks += 1`，记录 `fog_revealed`。
    4. 若为 `sea` 或 `desert`：不弹数字，无奖励，记录 `fog_revealed`。
  - 所有触碰的迷雾格全部翻完后：先执行 `_recompute_longest_road()` 与 `_check_active_victory()`；若游戏未结束且 `fog_gold_picks > 0`，再按有限银行动态截断逻辑进入 `GOLD_PICK`。

---

## 第二部分：后端架构与数据结构标准

以下设计严格对齐 `D:\Desktop\catan` 现有模块边界与函数签名。

### 1. `catan/board.py` 扩展设计

```python
TERRAIN_TO_RESOURCE: Dict[str, Optional[str]] = {
    "forest": "wood",
    "hills": "brick",
    "pasture": "sheep",
    "fields": "wheat",
    "mountains": "ore",
    "desert": None,
    "gold": None,   # 产出走 GOLD_PICK
    "sea": None,
    "fog": None,    # 未翻开迷雾占位（物理防透视）
}
```

- **`Tile` 新增字段**：
  - `island_id: Optional[int] = None`：`0` 表示主岛/已知起始岛，`1, 2, ...` 表示各独立外岛，海洋与未翻开迷雾为 `None`。
  - `is_fog: bool = False`：仅《迷雾岛》未翻开地块为 `True`。
- **`Board` 新增方法/属性**：
  - `edge_kind(edge_id: int) -> str`：动态返回 `"land" | "land_fog" | "coastal" | "sea"`。
  - `is_land_vertex(vertex_id: int) -> bool`：顶点至少邻接 1 块 `terrain not in ("sea", "fog")` 的地块。
  - `default_robber_tile_id: Optional[int]` 与 `default_pirate_tile_id: Optional[int]`（保留原 `desert_tile_id` 兼容标准局单测）。
  - 保留 `Board.generate_beginner()` 与 `Board.generate_random()` **零改动**。
  - 新增 `Board.generate_seafarers_shores(player_count: int, rng: Optional[random.Random] = None) -> Board`。
  - 新增 `Board.generate_seafarers_fog(rng: Optional[random.Random] = None) -> Tuple[Board, List[str], List[int]]`。
- **`Board.to_dict()` 新增字段**：
  - `bounds: {"min_x": float, "max_x": float, "min_y": float, "max_y": float}`（基于全部 `vertices` 与 `ports` 计算）。
  - 每个 `tile` 增加 `island_id`、`is_fog`；每个 `edge` 增加动态计算的 `edge_kind`。

### 2. `catan/rules.py` 状态机与数据模型

- **`GameConfig` 扩展**：
  - `mode` 支持 `"standard" | "1v1_fast" | "seafarers_shores" | "seafarers_fog"`。
  - 只读属性 `is_seafarers -> bool`：`self.mode.startswith("seafarers_")`。
  - `GameConfig.for_mode` 新增默认值：`seafarers_shores` → `victory_points=14`；`seafarers_fog` → `victory_points=12`。
- **`Phase` 枚举扩展**：
  - 新增 `GOLD_PICK = "GOLD_PICK"`。
  - 强盗与海盗移动复用 `ROBBER_MOVE` / `ROBBER_STEAL`，通过 `active_raider: Optional[str]`（`"robber" | "pirate" | None`）区分。
- **`PlayerState` 新增字段**：
  - `ships_left: int = 15`
  - `island_bonus_ids: Set[int] = field(default_factory=set)`
  - `bonus_vp: int = 0`（计入 `public_vp`、`total_vp` 与 `score_breakdown()` 返回项 `"bonus_vp"`）
- **`CatanGame` 新增字段**：
  - `robber_tile_id: Optional[int]`（兼容无沙漠棋盘外 `None`）
  - `pirate_tile_id: Optional[int] = None`
  - `active_raider: Optional[str] = None`
  - `ships: Dict[int, str] = {}`
  - `ships_built_this_turn: Set[int] = set()`（`end_turn` 清空）
  - `ship_moved_this_turn: bool = False`（`end_turn` 重置）
  - `pending_gold_picks: Dict[str, int] = {}`
  - `_phase_after_gold_pick: Phase = Phase.MAIN`
  - `_fog_terrain_deck: List[str] = []`（**服务端私有，绝不写入投影**）
  - `_fog_number_deck: List[int] = []`（**服务端私有，绝不写入投影**）
- **统一接口修正**：
  - `legal_steal_targets(player_id, tile_id=None, raider=None)`：省略 `tile_id` 时按 `self.active_raider` 自动读取 `robber_tile_id`（查建筑）或 `pirate_tile_id`（查船只），彻底统一 `rules.py`、`projection.py`、`room.py` 与 `ai.py` 的调用。

### 3. `catan/longest_road.py` 图论升级标准

1. **混合最长路线 `compute_longest_route_length(board, roads_by_edge, ships_by_edge, buildings_by_vertex, player_id)`**
   - 构造带边类型邻接表 `adj[v] -> List[(edge_id, next_v, kind)]`（`kind in ("road", "ship")`）。
   - 先分解连通分量，仅对边数 `> best` 的分量运行 DFS 剪枝，保证 30 边极端多环与 500 局 Fuzz 测试均保持毫秒级。
   - DFS 状态 `dfs(vertex, prev_kind, length)`：到达对手建筑停止继续延伸；当 `prev_kind is not None and kind != prev_kind` 时，必须校验 `buildings_by_vertex.get(vertex, (None,))[0] == player_id`。
   - 当 `ships_by_edge` 为空时与原 `compute_longest_road_length` 结果 100% 等价（保留原函数名作为兼容封装）。
2. **闭合航线判定 `is_ship_closed(board, ships_by_edge, buildings_by_vertex, player_id, edge_id) -> bool`**
   - 仅取 `player_id` 全部船边构造无向图 `G_ship`（**不**因对手建筑删点）。
   - 在含 `edge_id = (u, v)` 的连通分量 `C` 中收集己方建筑顶点集 `B`。
   - 若 `|B| < 2` 返回 `False`；若 `u in B and v in B` 直接返回 `True`。
   - 若仅 `u in B`（或对称地仅 `v in B`）：删去顶点 `u` 与边 `edge_id`，单次 BFS 检查 `v` 能否到达 `B \ {u}`。
   - 若 `u, v` 均不在 `B` 中：在移除 `edge_id` 的图上回溯枚举从 `u` 到任意 `b1 in B` 的简单路径（标记已占点集 `S`），再做一次 BFS 检查 `v` 在 `C \ S` 中能否到达 `B \ {b1}`。因船数 `≤ 15`，单次 `< 0.05ms` 且严格精确。
3. **可移动船只与目标边计算 `legal_movable_ships(player_id) -> Dict[str, List[int]]`**
   - 仅在 `self.config.is_seafarers and self.phase == Phase.MAIN and not self.ship_moved_this_turn` 时计算。
   - 候选源船 `eid = (u, v)` 满足：`eid not in ships_built_this_turn`、非海盗边、至少一端无己方建筑且在 `G_ship` 度为 `1`、`not is_ship_closed(..., eid)`。
   - 对每个候选源船 `eid`，在残余图 `ships - {eid}` 上计算满足敌村阻断的合法造船边集合 `targets`（排除 `eid` 本身）；仅保留 `targets` 非空的条目，返回 `{str(eid): targets}`。

### 4. Action API 与快照投影协议

#### 新增 / 扩展 Action（`POST /api/rooms/<code>/action`）

| `action` | `payload` | 适用阶段 | 说明与关键校验 |
| :--- | :--- | :--- | :--- |
| `place_setup_ship` | `{"edge_id": int}` | `SETUP_ROUND_1/2_ROAD` | 刚放初始村在海岸且 `edge_id` 为相邻 `sea`/`coastal` 边 |
| `build_ship` | `{"edge_id": int}` | `MAIN` | 扣 1 木 1 羊；入 `ships_built_this_turn`；触发迷雾翻牌 / 最长路线 / 胜负 |
| `move_ship` | `{"from_edge_id": int, "to_edge_id": int}` | `MAIN` | 校验源船可移与残余图目标合法；置 `ship_moved_this_turn = True`；落位后统一重算最长路线与迷雾翻牌 |
| `place_road_building_ship` | `{"edge_id": int}` | `ROAD_BUILDING` | 消耗 1 次道路建设次数放船，与放路共享计数 |
| `move_pirate` | `{"tile_id": int}` | `ROBBER_MOVE` | `tile_id` 为非原位合法 `sea` 格；置 `active_raider = "pirate"`；单目标自动抢、多目标转 `ROBBER_STEAL` |
| `steal_resource` | `{"target_id": str}` | `ROBBER_STEAL` | 复用现有 Action；按 `active_raider` 自动校验陆地建筑或海域船主 |
| `pick_gold_resources` | `{"cards": {res: int}}` | `GOLD_PICK` | 校验总张数等于 `pending_gold_picks[pid]` 且不超库存；扣减后动态裁剪其余待选者并按需恢复 `_phase_after_gold_pick` |

#### 快照投影新增字段（`project_game_state`）

- `config.is_seafarers`: `bool`
- `board.bounds`: `{min_x, max_x, min_y, max_y}`
- `ships`: `{str(edge_id): player_id}`
- `pirate_tile_id`: `int | None`
- `active_raider`: `"robber" | "pirate" | None`
- `pending_gold_picks`: `{player_id: int}`
- `players[*]` 新增：`ships_left`、`island_bonus_ids`、`bonus_vp`
- `final_scores[*]` 新增：`bonus_vp`（且 `total_vp` 包含 `bonus_vp`）
- `legal_actions` 新增：
  - `ship_edges: List[int]`
  - `movable_ship_edges: Dict[str, List[int]]`（JSON 键统一为字符串，前端显式 `.map(Number)`）
  - `pirate_tiles: List[int]`
  - `must_pick_gold_count: int`（非当前行动者处于 `GOLD_PICK` 时也正确返回！）

#### 新增 `event_log` 事件类型（全局公开，遵守官方公开信息边界）

- `built_ship`：`{player_id, edge_id}`
- `moved_ship`：`{player_id, from_edge_id, to_edge_id}`
- `pirate_moved`：`{player_id, tile_id}`
- `pirate_stole`：`{thief_id, victim_id}`（不暴露被抢资源名）
- `gold_picked`：`{player_id, resources: {res: int}}`（按官方规则公开所选资源，与 `production`/`year_of_plenty` 一致）
- `gold_skipped_empty_bank`：`{player_id}`
- `island_bonus_earned`：`{player_id, island_id, vp: 2}`
- `fog_revealed`：`{player_id, tile_id, terrain, number, bonus_resource}`

### 5. `catan/ai.py`、`catan/room.py` 与 `server.py` 适配标准

1. **AI 决策扩展（`catan/ai.py`）**：
   - `GOLD_PICK`：优先补齐距“升级城市 / 建村 / 造船”缺口最小的资源（严格避开银行 0 库存资源）。
   - 开局：若初始村在海岸且相邻外海/迷雾方向，优先放初始船。
   - 主阶段：在陆地高分建村点稀缺且存在未登外岛或未翻迷雾时造船（每回合限造 1–2 艘防无意义刷船），登岛后立即建村。
   - 7 点 / 骑士：比较陆地强盗与海盗船压制得分，择优调用 `move_robber` 或 `move_pirate`。
   - V1 约束：AI 暂不主动移船（避免来回震荡死循环）。
2. **房间托管、重开与节奏（`catan/room.py`）**：
   - `_run_minimal_autopilot_step` 必须补齐 4 处：① `GOLD_PICK` 自动按可用库存均分选满；② `ROBBER_MOVE` 无合法陆地时回退 `move_pirate`；③ `ROBBER_STEAL` 使用统一的 `legal_steal_targets(active_id)` 兼容海盗船；④ `ROAD_BUILDING` 无合法路边时回退 `place_road_building_ship`。
   - `tick()` AI 停顿清单补入：`pirate_moved`、`pirate_stole`、`fog_revealed`、`island_bonus_earned` → 全部触发 `AI_POST_EVENT_PAUSE_SEC`（`2.5s`）。
   - `max_players` 对 `seafarers_shores` / `seafarers_fog` 返回 `4`；`rematch()` 自动以相同 `config` 生成全新航海家对局并递增 `game_seq`。
3. **接口透传（`server.py`）**：
   - `POST /api/rooms/<code>/action` 无需新路由，仅在 `room.handle_action` 增加上述 7 个新/扩展 `action` 分发即可。

---

## 第三部分：验收测试矩阵（`tests/test_seafarers.py`，共 20 项）

后端实现完成时，必须全部通过以下 20 项核心用例 + 既有全部 `tests/` 回归测试：

1. **零回归**：既有 `tests/`（27 项）在无任何修改下 100% 通过。
2. **地图拓扑校验**：《新海岸》（4 人 42 格 / 3&2 人 35 格）与《迷雾岛》（42 格）无红数相邻、无港口重叠、主岛与外岛 `island_id` 划分正确、所有外岛/迷雾均可从主岛航海抵达、迷雾初始零 `land-fog` 边。
3. **造船与建村边/点合法性**：`land` 禁造船、`sea` 禁修路、`coastal` 路船互斥、船不可接道路末端、纯海洋顶点禁建村、己方船只末端登岛陆地顶点可建村。
4. **`land-fog` 边禁造船防非法状态**：验证已翻开陆地与相邻未翻迷雾的 `land_fog` 边只允许修路、禁止造船，且修路后即使翻出海洋道路依然合法。
5. **开局海岸落船**：主岛海岸初始村可放船；《新海岸》/《迷雾岛》禁止初始村直接落在外岛或迷雾上。
6. **移船 5 条禁令**：本回合新造船禁移；每回合限移 1 次；海盗船海域禁移出/移入；非末端船禁移；闭合航线禁移；移船目标不可连回刚腾空的孤立端点且受敌村阻断。
7. **闭合航线敌村插队裁定**：对手在己方闭合船链中间建村后，该船链仍视作闭合不可移动；从闭合船链分叉出去的开放支线末端仍可移动。
8. **混合最长路线**：路与船在空顶点/敌村相遇不合并计数；在己方村庄处相遇合并计数；移船瞬间不误丢最长贸易路线。
9. **道路建设卡混合放置**：支持 2 船、1 路 + 1 船；仅剩船无路可放时依然允许打出；两段之间禁止插建村庄。
10. **`PRE_ROLL` 阶段《道路建设》卡翻出迷雾金河**：第 1 段翻出金河后选完返回 `ROAD_BUILDING` 放第 2 段；第 2 段翻出金河后选完返回 `PRE_ROLL`（不跳骰）；若放第 1 段已达胜利分直接 `GAME_OVER`。
11. **单次行动同时触碰 2 块迷雾**：双金河累加选 2 张（非覆盖为 1）；1 陆地 + 1 金河先扣发固定资源再按余量算金河。
12. **金河多人并行选牌与有限银行防死锁**：多人同时相邻金河并行选完才进 `MAIN`；银行总库存小于多人合计需求时，先选者耗尽库存后，后选者上限自动动态截断/清空不死锁。
13. **无沙漠地图 + 友善强盗死锁回退**：3/2 人《新海岸》及《迷雾岛》初始化不崩溃；开启 `friendly_robber=True` 且全陆地受保护时能正确走海盗或安全回退/跳过。
14. **海盗船规则**：7 点与骑士卡可移海盗船；多船相邻同玩家仅抢 1 张；不封锁港口贸易；兼容友善强盗规则。
15. **外岛 +2 胜利分与终局计分板**：首次登外岛 +2 分；同玩家同外岛建第 2 村不重复加分；另一玩家首次登同岛同样 +2 分；`score_breakdown()` 含 `bonus_vp` 且总分准确；达 14 分即胜。
16. **迷雾岛防透视与翻牌**：未翻开前 `project_for` 与 `Board.to_dict()` 均不暴露真实地形/数字；翻陆地得 1 资源、翻金河触发自选、翻海洋无奖；达 12 分获胜。
17. **托管（`autopilot`）全分支防卡死**：覆盖 `GOLD_PICK`、海盗 `ROBBER_STEAL`、仅剩海盗的 `ROBBER_MOVE`、仅剩船边的 `ROAD_BUILDING`。
18. **`rematch` 完整重开校验**：航海家终局后重开局，验证 `ships`、`pirate_tile_id`、`island_bonus_ids`、`bonus_vp`、迷雾牌堆与 `game_seq` 全部干净重置。
19. **协议键类型与序列化校验**：验证 `movable_ship_edges` 经 `json.dumps` 往返后键为字符串且与 `move_ship` 参数一致。
20. **AI 完整对局冒烟（Fuzz）**：纯 AI + 真人混合在 `seafarers_shores`（2/3/4 人）与 `seafarers_fog` 模式下通过 `room.tick()` 稳定推进多局，无异常或死锁。

---

## 第四部分：前端多岛屿渲染、船只交互与视角适配规范

严格对齐 `web/js/board_svg.js`、`web/js/app.js`、`web/js/modals.js`、`web/index.html` 与 `web/styles.css` 现有架构，并遵守移动端低功耗/防发热红线。

### 1. 关键架构改造：`boardSig` 绑定 `game_seq` 与迷雾增量翻牌

- **现有问题（`board_svg.js:972`）**：当前 `boardSig` 拼接了所有地块的 `terrain:number`，翻开迷雾会触发 `_initBoard()` 清空重建整盘 SVG、丢失缩放视角并重播开场动画。
- **改造标准**：
  1. `boardView.render(g, uiState, gameSeq)` 使用 `${gameSeq || 0}|${g.board.tiles.length}` 作为 `boardSig`，保证同局迷雾翻牌永不重建 SVG，`rematch`（`game_seq` 递增）必定干净重建。
  2. 新增 `this.tileEls = new Map()`、`this.shipEls = new Map()`、`this.pirateEl` 与 `_updateRevealedTiles(board)`：仅当某格从 `is_fog=true` 翻开时，增量更新该格的 `<polygon>` / `<image>` / `.hex-shine` 闪光罩，移除 `?` 徽章，在 `layer-tokens` 增量绘数字片；若翻出陆地则同步向 `islandShoal` / `islandSand` 补绘海岸底衬。
  3. `boardView.reset()` 同步清空 `tileEls`、`shipEls`、`pirateEl`、`lastPirateTile`。

### 2. 多岛屿地形、海岸线与图层体系（`web/js/board_svg.js`）

- **13 层持久化图层顺序**：
  `ambient` → `islandShoal` → `islandSand` → `hexes` → `tokens` → `harbors` → `islandBadges` → `roads` → `ships` → `roadHubs` → `buildings` → `robber`（含 `pirate`） → `hotspots`
- **多岛屿海岸线（零 SVG Filter 高性能融合）**：
  - 标准局 / 1v1（无 `sea`/`fog` 地块）：保留原单岛 `blobPath`，零视觉回归。
  - 航海家多岛屿：为每块非 `sea`/非 `fog` 陆地格在 `islandShoal` 绘外扩浅滩六边形（`r = 1.30`，加粗 `stroke-width: 0.22; stroke-linejoin: round` 柔化尖角，填充 `rgba(195,232,244,0.28)`），在 `islandSand` 绘外扩沙滩六边形（`r = 1.15`，`stroke-width: 0.16; stroke-linejoin: round`，填充 `url(#island-sand)`）。**严禁使用 `feGaussianBlur` / `feDropShadow`**。
- **新增地块与棋子视觉（纯矢量零额外大包下载）**：
  - `sea`：轻量化半透明六边形航线网格（`fill: rgba(14,72,108,0.10)`、`stroke: rgba(255,255,255,0.12)`）。
  - `gold`：精致矢量金色河道 + 岸边暖绿地形纹（配径向渐变 `["#f7df6e", "#c98b18"]`），与数字令牌保持高对比度。
  - `fog`：静态柔和海雾渐变 + 居中 `?` 探索徽章（禁止云雾动画与 CSS `blur`）。
  - `ships`：纯 SVG 矢量帆船（船体+风帆，按边中点与方向角旋转，填玩家色 + `#fffdf7` 描边）；`roadHubs` 仅统计 `roads`，不为船只或路-船无村交点画白圆点。
  - `pirate`：精致黑帆海盗船矢量棋子（`id="pirate-piece"`），居中停泊在海洋格，`robber_tile_id === null` 或 `pirate_tile_id === null` 时隐藏对应棋子。
  - `islandBadges`：《新海岸》各外岛（`island_id >= 1`）质心显示 `+2 VP` 小徽章，本人已领则置灰打勾。

### 3. 前端交互、弹窗与配置对齐（`web/index.html`、`app.js`、`modals.js`）

1. **大厅建房配置（`index.html` & `app.js`）**：
   - `#cfg-mode` 新增 `<option value="seafarers_shores">航海家：新海岸（2–4人 · 14分）</option>` 与 `<option value="seafarers_fog">航海家：迷雾岛（2–4人 · 12分）</option>`。
   - `#cfg-vp` 补齐 `<option value="14">14 分（航海家推荐）</option>`，切换模式自动联动目标分。
2. **建造栏与移动端 375px 适配**：
   - `appState.buildMode` 扩展为 `"road" | "ship" | "move_ship" | "settlement" | "city" | null`，新增 `moveShipFrom: number | null`、`coastalChoice: "road" | "ship"`（`rematch` 与 `returnToLobby` 同步清零）。
   - 仅当 `game.config.is_seafarers === true` 时显示「造船」（`ships_left` + `1木1羊`）与「移船」按钮，并给 `.build-slots` 附加 `.seafarers-grid`（移动端 `<= 820px` 下切为 `grid-template-columns: repeat(3, 1fr)` 紧凑 3×2 网格，标准局维持原 4×1 不变）。延续点击禁用按钮弹出 `.build-hint-popover` 原因提示。
3. **两步移船交互**：
   - 第 1 步选源船：`ids = Object.keys(la.movable_ship_edges || {}).map(Number)`（务必转为 `Number`！），高亮可移船（天蓝 `#38bdf8`）。
   - 第 2 步选目标边：查 `la.movable_ship_edges[String(moveShipFrom)]` 高亮目标边（金色），点击后在 `#confirm-bar` 提供「确认移船 / 重选源船 / 取消」。
4. **海岸边路/船二选一（`SETUP_ROAD` / `ROAD_BUILDING`）**：
   - 当 `la.road_edges` 与 `la.ship_edges` 同时非空时，在 `#confirm-bar` 顶部提供分段切换胶囊 `放道路 | 放船只`；点击共有 `coastal` 边时可直接在确认条一键切换类型。
5. **双强盗选择（`ROBBER_MOVE` / `ROBBER_STEAL`）**：
   - `ROBBER_MOVE` 同屏高亮陆地候选（红虚线 + `放强盗`）与海洋候选（青蓝虚线 `#38bdf8` + `放海盗`）；更新 `#robber-float-card` 与 `modals.openSteal` 文案以区分陆地强盗与海盗船掠夺。
6. **金河自选弹窗（`GOLD_PICK`）与终局计分板**：
   - `modals.js` 新增 `openGoldPick` / `renderGoldPick`（复用弃牌弹窗布局，显示各资源实时银行余量，有限银行 0 库存禁 `+`）；`app.js` 自动弹窗块补齐 `GOLD_PICK` 弹/关窗。
   - `modals.js` `openFinalScores` 在 `is_seafarers` 时展示「外岛分（`bonus_vp`）」列。
   - `app.js` `renderEventLog` 与 `consumeNewEvents` 完整格式化全部 7 个新事件（`island_bonus_earned`、`fog_revealed` 等接入高光横幅与音效）。

### 4. 大棋盘视角适配与移动端性能/发热硬红线

1. **动态 `viewBox` 留白**：
   - 优先使用 `board.bounds`；桌面端（`>= 821px`）结合左上角 `#dice-box`、左侧银行条与右上带文字 `.mini-tools`，设置左留白 `1.1`、右留白 `0.7`、**顶留白 `1.15`**、底留白 `0.9`，确保 42 格大棋盘默认完整居中无遮挡。
   - 移动端（`<= 820px`）：大地图动态提升 `MAX_ZOOM = board.tiles.length > 25 ? 4.8 : 3.5`，边热区透明点击层 `stroke-width: 0.38`、顶点透明圆 `r: 0.36`，不劫持用户正在缩放的视角。
2. **低功耗与防发热硬约束**：
   - 零 60fps 持续 SVG 动画、零 `feGaussianBlur`/`feDropShadow`；
   - `board_svg.js` 的 `pointermove` / `touchmove` 引入单帧 `panFrame` rAF 节流合并 `_applyVB()`；
   - `styles.css` 移动端降级区块 `@media (max-width: 820px), (hover: none) and (pointer: coarse)` 同步为新增金河弹窗与切换条启用 `backdrop-filter: none`。

---

## 第五部分：推荐分阶段实施计划（3 个独立 PR）

1. **PR 1 — 地图与核心规则引擎**：`catan/board.py` + `catan/longest_road.py` + `catan/rules.py` + `catan/projection.py` + `tests/test_seafarers.py`（用例 1–16、19，确认既有 27 项零回归）。
2. **PR 2 — 房间托管、AI 与联机接口**：`catan/ai.py` + `catan/room.py` + `server.py` + `tests/test_seafarers.py`（补齐用例 17、18、20 含 AI 完整对局冒烟）。
3. **PR 3 — 前端多岛渲染、交互与低功耗验收**：`web/js/board_svg.js` + `web/js/app.js` + `web/js/modals.js` + `web/index.html` + `web/styles.css`（确认 1280px 桌面端与 375px 移动端可读性、`node --check` 语法全过、零回归）。
