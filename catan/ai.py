"""Rule-based heuristic AI player for Catan (Base Game, 1v1 Fast, and Seafarers).

Executes one clean, legal decision per call so the room watchdog can pace AI turns
naturally and human players can follow every move.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Set, Tuple

from .board import RESOURCES
from .longest_road import compute_longest_route_length
from .rules import BUILD_COSTS, CatanGame, Phase

NUMBER_PIPS: Dict[int, int] = {
    2: 1, 3: 2, 4: 3, 5: 4, 6: 5,
    8: 5, 9: 4, 10: 3, 11: 2, 12: 1,
}


def _vertex_pips(game: CatanGame, vid: int) -> int:
    total = 0
    for tid in game.board.vertices[vid].tile_ids:
        num = game.board.tiles[tid].number
        if num is not None:
            total += NUMBER_PIPS.get(num, 0)
    return total


def _owned_resources_from_board(game: CatanGame, player_id: str) -> Set[str]:
    owned: Set[str] = set()
    for vid, (owner, _bt) in game.buildings.items():
        if owner == player_id:
            for tid in game.board.vertices[vid].tile_ids:
                res = game.board.tiles[tid].resource
                if res:
                    owned.add(res)
    return owned


def _vertex_bonus_islands(game: CatanGame, player_id: str, vid: int) -> Set[int]:
    """Return uncollected bonus-VP island_ids adjacent to vertex vid for player_id."""
    p = game.players[player_id]
    mode = game.config.mode
    if mode == "seafarers_four_islands":
        cands = {
            game.board.tiles[tid].island_id
            for tid in game.board.vertices[vid].tile_ids
            if game.board.tiles[tid].island_id is not None
            and game.board.tiles[tid].island_id not in p.starting_island_ids
        }
        return cands - p.island_bonus_ids
    if mode in ("seafarers_shores", "seafarers_desert"):
        cands = {
            game.board.tiles[tid].island_id
            for tid in game.board.vertices[vid].tile_ids
            if game.board.tiles[tid].island_id is not None
            and game.board.tiles[tid].island_id >= 1
        }
        return cands - p.island_bonus_ids
    return set()


def _score_settlement_vertex(game: CatanGame, player_id: str, vid: int, setup: bool) -> float:
    v = game.board.vertices[vid]
    pips = 0.0
    gold_pips = 0.0
    res_set: Set[str] = set()
    for tid in v.tile_ids:
        t = game.board.tiles[tid]
        if t.number is not None:
            tp = NUMBER_PIPS.get(t.number, 0)
            pips += tp
            if t.terrain == "gold":
                gold_pips += tp
        if t.resource:
            res_set.add(t.resource)

    existing = _owned_resources_from_board(game, player_id)
    new_res = res_set - existing
    score = pips * 2.2 + len(res_set) * 1.6 + len(new_res) * (2.6 if setup else 1.2)

    if game.config.is_seafarers:
        score += gold_pips * 1.2
        if not setup and bool(_vertex_bonus_islands(game, player_id, vid)):
            # +2 VP first-landing island bonus is a top priority
            score += 14.0
        elif setup:
            # Mild coastal bonus so AI secures ship launchpads without giving up strong interior pips
            if any(game.board.edge_kind(eid) in ("coastal", "sea") for eid in v.edge_ids):
                score += 0.8

    if v.port_type is not None and v.port_type not in game.player_ports(player_id):
        if v.port_type == "3:1":
            score += 1.4
        elif v.port_type in res_set or v.port_type in existing:
            score += 2.6
        else:
            score += 0.7
    return score


def _score_road_edge(game: CatanGame, player_id: str, eid: int, chase_lr: bool = False) -> float:
    edge = game.board.edges[eid]
    p = game.players[player_id]

    own_verts: Set[int] = set()
    for vid, (owner, _bt) in game.buildings.items():
        if owner == player_id:
            own_verts.add(vid)
    for reid, owner in game.roads.items():
        if owner == player_id:
            own_verts.update(game.board.edges[reid].vertex_ids)

    new_verts = [vid for vid in edge.vertex_ids if vid not in own_verts]
    best = 0.0
    for vid in new_verts:
        # Reward edges reaching a NEW open buildable settlement spot
        if game._distance_rule_ok(vid):
            s = _score_settlement_vertex(game, player_id, vid, setup=False) + 4.0
            if bool(_vertex_bonus_islands(game, player_id, vid)):
                s += 8.0
            best = max(best, s)
        else:
            # Look 1 hop further from the newly reached endpoint
            for nvid in game.board.vertices[vid].neighbor_vertex_ids:
                if nvid not in own_verts and game._distance_rule_ok(nvid):
                    ns = _score_settlement_vertex(game, player_id, nvid, setup=False) * 0.65
                    if bool(_vertex_bonus_islands(game, player_id, nvid)):
                        ns += 5.0
                    best = max(best, ns)
        # In Through the Desert, reward pushing land roads across desert tiles toward unclaimed NW strip
        if game.config.mode == "seafarers_desert" and 1 not in p.island_bonus_ids:
            if any(game.board.tiles[tid].terrain == "desert" for tid in game.board.vertices[vid].tile_ids):
                best = max(best, 5.5)

    if not new_verts:
        # Both endpoints already in network: penalize redundant loop unless it grows Longest Road
        best -= 3.0

    if chase_lr:
        sim_roads = dict(game.roads)
        sim_roads[eid] = player_id
        new_lr = compute_longest_route_length(game.board, sim_roads, game.ships, game.buildings, player_id)
        if new_lr > p.longest_road_length:
            best += (new_lr - p.longest_road_length) * 6.5

    return best


def _score_ship_edge(game: CatanGame, player_id: str, eid: int) -> float:
    """Score a candidate ship edge by outer-island landing, fog exploration, and open spots."""
    edge = game.board.edges[eid]
    p = game.players[player_id]

    own_verts: Set[int] = set()
    for vid, (owner, _bt) in game.buildings.items():
        if owner == player_id:
            own_verts.add(vid)
    for reid, owner in game.roads.items():
        if owner == player_id:
            own_verts.update(game.board.edges[reid].vertex_ids)
    for seid, owner in game.ships.items():
        if owner == player_id:
            own_verts.update(game.board.edges[seid].vertex_ids)

    touches_fog = any(game.board.tiles[tid].terrain == "fog" for tid in edge.tile_ids)
    best = 9.0 if touches_fog else 0.0
    if game.config.mode == "seafarers_tribe":
        gift = game.board.tribe_gifts.get(eid)
        if gift is not None and gift.get("claimed_by") is None:
            gkind = gift.get("kind")
            best = max(best, 16.0 if gkind == "vp" else (14.0 if gkind == "harbor" else 13.0))
    elif game.config.mode == "seafarers_cloth":
        for vid in edge.vertex_ids:
            vil = game.board.villages.get(vid)
            if vil is not None and player_id not in vil["connected_players"] and vil["cloth_left"] > 0:
                best = max(best, 15.0 + NUMBER_PIPS.get(vil["number"], 0) * 1.2)
    elif game.config.mode == "seafarers_pirates" and not game.players[player_id].conquered_fortress:
        fort = game._own_fortress(player_id)
        if fort is not None:
            f_vid = int(fort["vertex_id"])
            dist = game._bfs_vertex_distances([f_vid])
            min_d = min(dist.get(v, 50) for v in edge.vertex_ids)
            best = max(best, max(0.0, 20.0 - min_d * 2.5))
            if f_vid in edge.vertex_ids:
                best = max(best, 26.0)
    elif game.config.mode == "seafarers_wonders":
        for vid in edge.vertex_ids:
            if vid in game.board.strait_vertices:
                best = max(best, 11.0)

    for vid in edge.vertex_ids:
        v = game.board.vertices[vid]
        if any(game.board.tiles[tid].terrain == "fog" for tid in v.tile_ids):
            best = max(best, 8.5)
        if game._distance_rule_ok(vid):
            s = _score_settlement_vertex(game, player_id, vid, setup=False) + 4.0
            if bool(_vertex_bonus_islands(game, player_id, vid)):
                s += 12.0
            best = max(best, s)
        else:
            for nvid in v.neighbor_vertex_ids:
                nv = game.board.vertices[nvid]
                if any(game.board.tiles[tid].terrain == "fog" for tid in nv.tile_ids):
                    best = max(best, 5.0)
                if game._distance_rule_ok(nvid):
                    ns = _score_settlement_vertex(game, player_id, nvid, setup=False) * 0.65
                    if bool(_vertex_bonus_islands(game, player_id, nvid)):
                        ns += 6.0
                    best = max(best, ns)

    # Penalize closing redundant loops in open water when neither endpoint opens new value
    v1, v2 = edge.vertex_ids
    if v1 in own_verts and v2 in own_verts and best < 8.0:
        best -= 5.0
    return best


def _choose_discard_bundle(game: CatanGame, player_id: str, need: int) -> Dict[str, int]:
    """Keep balanced resources useful for cities/settlements; discard duplicates first."""
    p = game.players[player_id]
    rem = dict(p.resources)
    discard: Dict[str, int] = {r: 0 for r in RESOURCES}
    # Priority order to KEEP (wheat/ore for cities, wood/brick for expansion, sheep last)
    keep_weight = {"wheat": 1.3, "ore": 1.25, "wood": 1.15, "brick": 1.15, "sheep": 1.0}

    for _ in range(need):
        candidates = [r for r in RESOURCES if rem[r] > 0]
        if not candidates:
            break
        # Discard the resource with highest excess relative to keep_weight
        pick = max(candidates, key=lambda r: (rem[r] / keep_weight[r], rem[r]))
        rem[pick] -= 1
        discard[pick] += 1
    return {r: c for r, c in discard.items() if c > 0}


def _choose_gold_bundle(game: CatanGame, player_id: str, need: int) -> Dict[str, int]:
    """Pick gold river resources to fill the smallest gap for City/Settlement/Ship, respecting bank stock."""
    p = game.players[player_id]
    goals: List[Tuple[int, Dict[str, int]]] = []
    if game.legal_city_vertices(player_id):
        goals.append((0, BUILD_COSTS["city"]))
    if game.legal_settlement_vertices(player_id, setup=False) or p.settlements_left > 0:
        goals.append((1, BUILD_COSTS["settlement"]))
    if game.config.is_seafarers and p.ships_left > 0:
        goals.append((2, BUILD_COSTS["ship"]))
    if p.roads_left > 0:
        goals.append((3, BUILD_COSTS["road"]))
    if game.dev_deck:
        goals.append((4, BUILD_COSTS["dev_card"]))

    # Order goals by smallest non-zero missing gap first, then priority
    scored_missing: List[Tuple[int, int, List[str]]] = []
    for prio, cost in goals:
        miss = _missing_for_cost(p.resources, cost)
        if miss:
            scored_missing.append((len(miss), prio, miss))
    scored_missing.sort(key=lambda item: (item[0], item[1]))

    preferred: List[str] = []
    for _gap, _prio, miss in scored_missing:
        preferred.extend(miss)
    preferred.extend(["wheat", "ore", "wood", "sheep", "brick"])

    rem_bank = dict(game.bank)
    bundle: Dict[str, int] = {}
    picked = 0

    for r in preferred:
        if picked >= need:
            break
        if game.config.infinite_bank or rem_bank.get(r, 0) > 0:
            bundle[r] = bundle.get(r, 0) + 1
            if not game.config.infinite_bank:
                rem_bank[r] -= 1
            picked += 1

    while picked < need:
        avail = [r for r in RESOURCES if game.config.infinite_bank or rem_bank.get(r, 0) > 0]
        if not avail:
            break
        avail.sort(key=lambda r: (p.resources[r] + bundle.get(r, 0), -rem_bank.get(r, 0)))
        r = avail[0]
        bundle[r] = bundle.get(r, 0) + 1
        if not game.config.infinite_bank:
            rem_bank[r] -= 1
        picked += 1

    return bundle


def _robber_tile_score(game: CatanGame, player_id: str, tid: int) -> float:
    t = game.board.tiles[tid]
    pips = NUMBER_PIPS.get(t.number or 0, 0)
    if pips == 0:
        # Desert / 0-pip tile is harmless: strictly better than hurting own production
        return 0.0
    opponents = [pid for pid in game.player_order if pid != player_id]
    max_opp_vp = max((game.public_vp(pid) for pid in opponents), default=0)
    gold_mult = 1.25 if t.terrain == "gold" else 1.0
    opp_impact = 0.0
    own_impact = 0.0
    for vid in t.vertex_ids:
        b = game.buildings.get(vid)
        if not b:
            continue
        owner, btype = b
        mult = 2.0 if btype == "city" else 1.0
        if owner == player_id:
            own_impact += pips * mult * gold_mult
        else:
            leader_mult = 1.4 if game.public_vp(owner) == max_opp_vp and max_opp_vp >= 4 else 1.0
            has_cards = 1.15 if game.players[owner].hand_size > 0 else 0.85
            opp_impact += pips * mult * gold_mult * leader_mult * has_cards
    return opp_impact - own_impact * 2.8


def _choose_raider_move(game: CatanGame, player_id: str) -> Optional[Tuple[str, int]]:
    """Choose the best legal move between land robber and sea pirate."""
    legal_robber = game.legal_robber_tiles(player_id)
    legal_pirate = game.legal_pirate_tiles(player_id) if game.config.is_seafarers else []

    opponents = [pid for pid in game.player_order if pid != player_id]
    max_opp_vp = max((game.public_vp(pid) for pid in opponents), default=0)

    def robber_score(tid: int) -> float:
        return _robber_tile_score(game, player_id, tid)

    def pirate_score(tid: int) -> float:
        t = game.board.tiles[tid]
        opp_ships: Dict[str, int] = {}
        own_ships = 0
        for eid in t.edge_ids:
            owner = game.ships.get(eid)
            if owner == player_id:
                own_ships += 1
            elif owner is not None:
                opp_ships[owner] = opp_ships.get(owner, 0) + 1
        opp_impact = 0.0
        for owner, cnt in opp_ships.items():
            leader_mult = 1.4 if game.public_vp(owner) == max_opp_vp and max_opp_vp >= 4 else 1.0
            steal_bonus = 8.0 if game.players[owner].hand_size > 0 else 2.0
            opp_impact += (steal_bonus + cnt * 3.0) * leader_mult
        return opp_impact - own_ships * 6.0

    best_robber: Optional[Tuple[float, int]] = None
    if legal_robber:
        rtid = max(legal_robber, key=robber_score)
        best_robber = (robber_score(rtid), rtid)

    best_pirate: Optional[Tuple[float, int]] = None
    if legal_pirate:
        ptid = max(legal_pirate, key=pirate_score)
        best_pirate = (pirate_score(ptid), ptid)

    if best_robber is not None and best_pirate is not None:
        if best_pirate[0] > best_robber[0]:
            return ("pirate", best_pirate[1])
        return ("robber", best_robber[1])
    if best_robber is not None:
        return ("robber", best_robber[1])
    if best_pirate is not None:
        return ("pirate", best_pirate[1])
    return None


def _choose_steal_target(game: CatanGame, player_id: str) -> Optional[str]:
    targets = game.legal_steal_targets(player_id)
    if not targets:
        return None
    return max(targets, key=lambda pid: (game.public_vp(pid), game.players[pid].hand_size))


def _missing_for_cost(res: Dict[str, int], cost: Dict[str, int]) -> List[str]:
    missing: List[str] = []
    for r, amt in cost.items():
        diff = amt - res.get(r, 0)
        if diff > 0:
            missing.extend([r] * diff)
    return missing


def _try_smart_bank_trade(game: CatanGame, player_id: str, want_road: bool = True) -> bool:
    """Use bank/port trade if AI can afford the remaining 1–2 missing cards for a high-value build."""
    p = game.players[player_id]
    goals: List[Tuple[str, Dict[str, int]]] = []
    if game.legal_city_vertices(player_id):
        goals.append(("city", BUILD_COSTS["city"]))
    if game.legal_settlement_vertices(player_id, setup=False):
        goals.append(("settlement", BUILD_COSTS["settlement"]))
    if game.config.is_seafarers and len(game.ships_built_this_turn) < 2 and game.legal_ship_edges(player_id):
        goals.append(("ship", BUILD_COSTS["ship"]))
    if game.dev_deck:
        goals.append(("dev_card", BUILD_COSTS["dev_card"]))
    if want_road and game.legal_road_edges(player_id):
        goals.append(("road", BUILD_COSTS["road"]))

    for _goal_name, cost in goals:
        missing = _missing_for_cost(p.resources, cost)
        if not (1 <= len(missing) <= 2):
            continue
        # Ensure bank can supply all missing cards
        if not game.config.infinite_bank:
            needed_counts: Dict[str, int] = {}
            for r in missing:
                needed_counts[r] = needed_counts.get(r, 0) + 1
            if any(game.bank[r] < cnt for r, cnt in needed_counts.items()):
                continue

        # Check total bank trades affordable from surplus without breaking the goal
        total_trades_avail = 0
        candidates: List[Tuple[int, int, str]] = []
        for r in RESOURCES:
            rate = game.best_bank_rate(player_id, r)
            surplus = p.resources[r] - cost.get(r, 0)
            if surplus >= rate:
                total_trades_avail += surplus // rate
                candidates.append((rate, -surplus, r))
        if total_trades_avail < len(missing):
            continue

        need_res = missing[0]
        # Prefer lowest bank rate; tie-break by largest surplus
        candidates.sort()
        for _rate, _neg_surplus, give_res in candidates:
            if give_res != need_res:
                game.bank_trade(player_id, give_res, need_res)
                return True
    return False


def respond_ai_to_open_trades(game: CatanGame, ai_ids: Set[str], now_ts: float) -> bool:
    """Let AI seats evaluate and respond to pending human domestic trade offers."""
    if game.phase != Phase.MAIN:
        return False
    acted = False
    for offer in list(game.trade_offers.values()):
        if offer.status != "open":
            continue
        init_vp = game.public_vp(offer.initiator_id)
        for ai_id in list(offer.responses.keys()):
            if ai_id not in ai_ids or offer.responses.get(ai_id) != "pending":
                continue
            p = game.players[ai_id]
            # Can AI even afford what initiator wants?
            if not game._can_afford(p, offer.want):
                game.respond_trade(ai_id, offer.offer_id, "reject", now=now_ts)
                acted = True
                continue
            give_total = sum(offer.want.values())  # what AI gives
            recv_total = sum(offer.give.values())  # what AI receives

            # Anti-kingmaking: refuse trades that hand victory to a leader at VP - 1 or VP - 2
            if init_vp >= game.config.victory_points - 1:
                game.respond_trade(ai_id, offer.offer_id, "reject", now=now_ts)
                acted = True
                continue
            if init_vp >= game.config.victory_points - 2 and recv_total < give_total + 2:
                game.respond_trade(ai_id, offer.offer_id, "reject", now=now_ts)
                acted = True
                continue

            # In zero-sum 1v1_fast, never accept flat 1:1 trades on opponent's turn
            if game.config.mode == "1v1_fast" and recv_total <= give_total:
                game.respond_trade(ai_id, offer.offer_id, "reject", now=now_ts)
                acted = True
                continue

            # Protect scarce city resources (ore/wheat) when AI can upgrade a city
            giving_city_key = bool(game.legal_city_vertices(ai_id)) and any(
                r in ("ore", "wheat") and (p.resources[r] - amt) < BUILD_COSTS["city"][r]
                for r, amt in offer.want.items()
            )
            if giving_city_key and recv_total <= give_total:
                game.respond_trade(ai_id, offer.offer_id, "reject", now=now_ts)
                acted = True
                continue

            useful = any(p.resources[r] <= 1 for r in offer.give)
            no_self_starve = all(p.resources[r] - amt >= 1 for r, amt in offer.want.items())
            if recv_total >= give_total and useful and (no_self_starve or recv_total > give_total):
                game.respond_trade(ai_id, offer.offer_id, "accept", now=now_ts)
            else:
                game.respond_trade(ai_id, offer.offer_id, "reject", now=now_ts)
            acted = True
    return acted


def _knight_wins_immediately(game: CatanGame, player_id: str) -> bool:
    """True if playing a Knight right now grants Largest Army (+2 VP) and reaches victory_points."""
    p = game.players[player_id]
    if game.largest_army_holder == player_id:
        return False
    next_knights = p.knights_played + 1
    if next_knights >= 3 and next_knights > game.largest_army_size:
        return (game.total_vp(player_id) + 2) >= game.config.victory_points
    return False


def _estimate_monopoly_yield(game: CatanGame, player_id: str) -> Tuple[str, int]:
    """Return (best_resource, estimated_opponent_cards) for playing Monopoly."""
    p = game.players[player_id]
    if not game.config.infinite_bank:
        opp_held = {r: max(0, 19 - game.bank[r] - p.resources[r]) for r in RESOURCES}
        best_r = max(RESOURCES, key=lambda r: (opp_held[r], -p.resources[r]))
        return best_r, opp_held[best_r]

    # Infinite bank fallback: estimate from opponents' adjacent tile pips scaled by their hand sizes
    opp_total_cards = sum(game.players[pid].hand_size for pid in game.player_order if pid != player_id)
    if opp_total_cards <= 0:
        return "ore", 0
    weights: Dict[str, float] = {r: 0.0 for r in RESOURCES}
    for vid, (owner, btype) in game.buildings.items():
        if owner == player_id or game.players[owner].hand_size <= 0:
            continue
        mult = 2.0 if btype == "city" else 1.0
        for tid in game.board.vertices[vid].tile_ids:
            tile = game.board.tiles[tid]
            if tile.resource in weights and tile.number is not None:
                weights[tile.resource] += NUMBER_PIPS.get(tile.number, 0) * mult
    best_r = max(RESOURCES, key=lambda r: weights[r])
    total_w = sum(weights.values()) or 1.0
    est = int(round(opp_total_cards * (weights[best_r] / total_w)))
    return best_r, est


def run_ai_step(game: CatanGame, ai_ids: Set[str], now_ts: float) -> bool:
    """Execute a single heuristic step for an AI seat if one needs to act. Returns True if state changed."""
    if game.phase == Phase.GAME_OVER or not ai_ids:
        return False

    # 1. Parallel discard phase: any pending AI discards smartly
    if game.phase == Phase.DISCARD:
        acted = False
        for pid in list(game.pending_discards.keys()):
            if pid in ai_ids and pid in game.pending_discards:
                bundle = _choose_discard_bundle(game, pid, game.pending_discards[pid])
                game.discard_resources(pid, bundle)
                acted = True
        if acted:
            return True

    # 1b. Parallel gold-river pick phase: any pending AI picks needed resources respecting bank stock
    if game.phase == Phase.GOLD_PICK:
        acted = False
        for pid in list(game.pending_gold_picks.keys()):
            if pid in ai_ids and pid in game.pending_gold_picks:
                bundle = _choose_gold_bundle(game, pid, game.pending_gold_picks[pid])
                game.pick_gold_resources(pid, bundle)
                acted = True
        if acted:
            return True

    # 2. Respond to open domestic trade offers from human players
    if respond_ai_to_open_trades(game, ai_ids, now_ts):
        return True

    active_id = game.current_player_id
    if active_id not in ai_ids:
        return False

    p = game.players[active_id]

    # 2b. Forgotten Tribe harbor placement
    if game.phase == Phase.PLACE_HARBOR:
        edges = game.legal_harbor_placement_edges(active_id)
        if edges:
            ptype = game.pending_harbor_type or "3:1"
            def _harbor_score(eid: int) -> float:
                sc = 0.0
                for vid in game.board.edges[eid].vertex_ids:
                    b = game.buildings.get(vid)
                    if b and b[0] == active_id:
                        sc += 4.0 if b[1] == "city" else 2.0
                    for tid in game.board.vertices[vid].tile_ids:
                        t = game.board.tiles[tid]
                        if t.number:
                            tp = NUMBER_PIPS.get(t.number, 0)
                            sc += tp * (1.8 if t.resource == ptype else 0.4)
                return sc
            best_e = max(edges, key=_harbor_score)
            game.place_tribe_harbor(active_id, best_e)
            return True
        return False

    # 3. Setup snake draft
    if game.phase in (Phase.SETUP_ROUND_1_SETTLEMENT, Phase.SETUP_ROUND_2_SETTLEMENT):
        legal = game.legal_settlement_vertices(active_id, setup=True)
        best_v = max(legal, key=lambda vid: _score_settlement_vertex(game, active_id, vid, setup=True))
        game.place_setup_settlement(active_id, best_v)
        return True

    if game.phase in (Phase.SETUP_ROUND_1_ROAD, Phase.SETUP_ROUND_2_ROAD):
        road_edges = game.legal_road_edges(active_id, must_connect_vertex=game.setup_last_settlement_vertex)
        ship_edges = (
            game.legal_ship_edges(active_id, must_connect_vertex=game.setup_last_settlement_vertex)
            if game.config.is_seafarers
            else []
        )
        if ship_edges and not road_edges:
            best_se = max(ship_edges, key=lambda eid: _score_ship_edge(game, active_id, eid))
            game.place_setup_ship(active_id, best_se)
            return True
        if ship_edges and road_edges:
            best_se = max(ship_edges, key=lambda eid: _score_ship_edge(game, active_id, eid))
            best_re = max(road_edges, key=lambda eid: _score_road_edge(game, active_id, eid))
            if _score_ship_edge(game, active_id, best_se) >= _score_road_edge(game, active_id, best_re):
                game.place_setup_ship(active_id, best_se)
                return True
            game.place_setup_road(active_id, best_re)
            return True
        if road_edges:
            best_e = max(road_edges, key=lambda eid: _score_road_edge(game, active_id, eid))
            game.place_setup_road(active_id, best_e)
            return True
        return False

    # 4. Pre-roll: play knight if it wins immediately or robber/pirate hurts own production/ships, else roll dice
    if game.phase == Phase.PRE_ROLL:
        if not game.dev_card_played_this_turn and "knight" in p.dev_cards:
            has_raider_move = bool(game.legal_robber_tiles(active_id)) or (
                game.config.is_seafarers and bool(game.legal_pirate_tiles(active_id))
            )
            if has_raider_move and _knight_wins_immediately(game, active_id):
                game.play_dev_card(active_id, "knight")
                return True
            blocks_me = False
            if game.robber_tile_id is not None:
                rt = game.board.tiles[game.robber_tile_id]
                blocks_me = any(
                    game.buildings.get(vid) and game.buildings[vid][0] == active_id
                    for vid in rt.vertex_ids
                )
            if not blocks_me and game.config.is_seafarers and game.pirate_tile_id is not None:
                pt = game.board.tiles[game.pirate_tile_id]
                blocks_me = any(game.ships.get(eid) == active_id for eid in pt.edge_ids)
            if blocks_me and has_raider_move:
                game.play_dev_card(active_id, "knight")
                return True
        game.roll_dice(active_id)
        return True

    # 5. Robber / Pirate move & steal
    if game.phase == Phase.ROBBER_MOVE:
        choice = _choose_raider_move(game, active_id)
        if choice is None:
            return False
        raider_kind, tid = choice
        if raider_kind == "pirate":
            game.move_pirate(active_id, tid)
        else:
            game.move_robber(active_id, tid)
        return True

    if game.phase == Phase.ROBBER_STEAL:
        target = _choose_steal_target(game, active_id)
        if target is None:
            return False
        game.steal_resource(active_id, target)
        return True

    # 6. Road Building free roads / ships
    if game.phase == Phase.ROAD_BUILDING:
        road_edges = game.legal_road_edges(active_id)
        ship_edges = game.legal_ship_edges(active_id) if game.config.is_seafarers else []
        if road_edges and ship_edges:
            best_re = max(road_edges, key=lambda eid: _score_road_edge(game, active_id, eid))
            best_se = max(ship_edges, key=lambda eid: _score_ship_edge(game, active_id, eid))
            if _score_ship_edge(game, active_id, best_se) > _score_road_edge(game, active_id, best_re):
                game.place_road_building_ship(active_id, best_se)
            else:
                game.place_road_building_road(active_id, best_re)
            return True
        if road_edges:
            best_e = max(road_edges, key=lambda eid: _score_road_edge(game, active_id, eid))
            game.place_road_building_road(active_id, best_e)
            return True
        if ship_edges:
            best_se = max(ship_edges, key=lambda eid: _score_ship_edge(game, active_id, eid))
            game.place_road_building_ship(active_id, best_se)
            return True
        return False

    # 7. MAIN phase: dev cards -> scenario actions -> builds -> smart bank trade -> end turn
    if game.phase == Phase.MAIN:
        if not game.dev_card_played_this_turn:
            # Pirate Islands: upgrade regular ship into warship ASAP
            if (
                game.config.mode == "seafarers_pirates"
                and "knight" in p.dev_cards
                and game._closest_regular_ship_to_home(active_id) is not None
            ):
                game.play_dev_card(active_id, "knight")
                return True
            has_raider_move = bool(game.legal_robber_tiles(active_id)) or (
                game.config.is_seafarers and bool(game.legal_pirate_tiles(active_id))
            )
            # Instant-win Knight check comes first
            if "knight" in p.dev_cards and has_raider_move and _knight_wins_immediately(game, active_id):
                game.play_dev_card(active_id, "knight")
                return True

            # Play Monopoly only when opponents actually hold enough of the target resource
            if "monopoly" in p.dev_cards:
                target_res, est_gain = _estimate_monopoly_yield(game, active_id)
                min_gain = 2 if game.config.mode == "1v1_fast" else 3
                if est_gain >= min_gain:
                    game.play_dev_card(active_id, "monopoly", monopoly_resource=target_res)
                    return True

            # Play Year of Plenty for missing city/settlement resources
            if "year_of_plenty" in p.dev_cards and (game.config.infinite_bank or sum(game.bank.values()) > 0):
                want_count = 2 if (game.config.infinite_bank or sum(game.bank.values()) >= 2) else 1
                picks: List[str] = []
                temp_bank = dict(game.bank)
                preferred: List[str] = []
                if game.legal_city_vertices(active_id):
                    preferred.extend(_missing_for_cost(p.resources, BUILD_COSTS["city"]))
                if game.legal_settlement_vertices(active_id, setup=False):
                    preferred.extend(_missing_for_cost(p.resources, BUILD_COSTS["settlement"]))
                preferred.extend(["wheat", "ore", "wood", "brick", "sheep"])
                for r in preferred:
                    if len(picks) >= want_count:
                        break
                    if game.config.infinite_bank or temp_bank[r] > 0:
                        picks.append(r)
                        temp_bank[r] -= 1
                if len(picks) == want_count:
                    game.play_dev_card(active_id, "year_of_plenty", resources=picks)
                    return True

            can_rb_road = p.roads_left > 0 and bool(game.legal_road_edges(active_id))
            can_rb_ship = game.config.is_seafarers and p.ships_left > 0 and bool(game.legal_ship_edges(active_id))
            if "road_building" in p.dev_cards and (can_rb_road or can_rb_ship):
                game.play_dev_card(active_id, "road_building")
                return True

            # Smart Knight play: only contest/defend Largest Army or genuinely improve robber impact
            if "knight" in p.dev_cards and has_raider_move:
                max_opp_knights = max(
                    (game.players[pid].knights_played for pid in game.player_order if pid != active_id),
                    default=0,
                )
                need_army = (game.largest_army_holder != active_id) or (max_opp_knights >= p.knights_played - 1)
                cur_robber_score = (
                    _robber_tile_score(game, active_id, game.robber_tile_id)
                    if game.robber_tile_id is not None
                    else -999.0
                )
                legal_r = game.legal_robber_tiles(active_id)
                best_r_score = max((_robber_tile_score(game, active_id, tid) for tid in legal_r), default=-999.0)
                upgrades_robber = best_r_score > max(0.0, cur_robber_score + 0.5)
                if need_army or upgrades_robber:
                    game.play_dev_card(active_id, "knight")
                    return True

        # PR 3 scenario actions: attack pirate fortress / build wonder
        if game.config.mode == "seafarers_pirates" and game.can_attack_fortress(active_id):
            if game._player_warship_count(active_id) >= 2:
                game.attack_fortress(active_id)
                return True
        if game.config.mode == "seafarers_wonders":
            buildable_wonders = game.legal_buildable_wonders(active_id)
            if buildable_wonders:
                game.build_wonder(active_id, buildable_wonders[0])
                return True

        # Build priority 1: Upgrade to City
        city_verts = game.legal_city_vertices(active_id)
        if city_verts and game._can_afford(p, BUILD_COSTS["city"]):
            best_v = max(city_verts, key=lambda vid: _vertex_pips(game, vid))
            game.upgrade_city(active_id, best_v)
            return True

        # Build priority 2: Build Settlement (immediately lands on outer islands when reachable)
        sett_verts = game.legal_settlement_vertices(active_id, setup=False)
        if sett_verts and game._can_afford(p, BUILD_COSTS["settlement"]):
            best_v = max(sett_verts, key=lambda vid: _score_settlement_vertex(game, active_id, vid, setup=False))
            game.build_settlement(active_id, best_v)
            return True

        # Build priority 3: Build Ship (Seafarers, capped at 2/turn) or Road
        need_expansion = len(sett_verts) == 0 and p.settlements_left > 0
        close_to_lr = p.longest_road_length >= max(3, game.longest_road_length - 1)
        over_discard = p.hand_size >= game.config.discard_limit

        ship_edges = (
            game.legal_ship_edges(active_id)
            if (game.config.is_seafarers and len(game.ships_built_this_turn) < 2)
            else []
        )
        can_build_ship = bool(ship_edges) and game._can_afford(p, BUILD_COSTS["ship"])
        road_edges = game.legal_road_edges(active_id)
        can_build_road = bool(road_edges) and game._can_afford(p, BUILD_COSTS["road"])

        best_se = max(ship_edges, key=lambda eid: _score_ship_edge(game, active_id, eid)) if can_build_ship else None
        best_ship_score = _score_ship_edge(game, active_id, best_se) if best_se is not None else -999.0
        best_re = (
            max(road_edges, key=lambda eid: _score_road_edge(game, active_id, eid, chase_lr=close_to_lr))
            if can_build_road
            else None
        )
        best_road_score = (
            _score_road_edge(game, active_id, best_re, chase_lr=close_to_lr)
            if best_re is not None
            else -999.0
        )

        want_ship = best_se is not None and best_ship_score > 0 and (
            need_expansion or close_to_lr or best_ship_score >= 6.0 or over_discard
        )
        want_road_goal = need_expansion or close_to_lr or over_discard
        want_road = best_re is not None and want_road_goal

        if want_ship and (not want_road or best_ship_score >= best_road_score):
            game.build_ship(active_id, best_se)
            return True
        if want_road and best_re is not None:
            game.build_road(active_id, best_re)
            return True

        # Build priority 4: Buy Dev Card
        if game.dev_deck and game._can_afford(p, BUILD_COSTS["dev_card"]):
            game.buy_dev_card(active_id)
            return True

        # Smart Bank / Port trade to unlock a build (only trade for roads if AI actually wants a road)
        if _try_smart_bank_trade(game, active_id, want_road=want_road_goal):
            return True

        game.end_turn(active_id)
        return True

    return False
