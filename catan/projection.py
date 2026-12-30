"""Server-authoritative state projection enforcing strict public/private visibility."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from .board import RESOURCES
from .rules import BUILD_COSTS, CatanGame, Phase, WONDERS_CATALOG


def _legal_actions_for_viewer(game: CatanGame, viewer_id: str) -> Dict[str, Any]:
    """Compute legal move targets for viewer_id so clients can highlight valid spots."""
    if viewer_id not in game.players or game.phase == Phase.GAME_OVER:
        return {}

    p = game.players[viewer_id]
    is_active = viewer_id == game.current_player_id
    out: Dict[str, Any] = {
        "is_active": is_active,
        "must_discard_count": game.pending_discards.get(viewer_id, 0) if game.phase == Phase.DISCARD else 0,
        "must_pick_gold_count": game.pending_gold_picks.get(viewer_id, 0) if game.phase == Phase.GOLD_PICK else 0,
        "settlement_vertices": [],
        "road_edges": [],
        "ship_edges": [],
        "movable_ship_edges": {},
        "harbor_placement_edges": [],
        "city_vertices": [],
        "robber_tiles": [],
        "pirate_tiles": [],
        "steal_targets": [],
        "can_roll": False,
        "can_buy_dev_card": False,
        "can_end_turn": False,
        "playable_dev_cards": [],
    }

    if not is_active:
        return out

    if game.phase in (Phase.SETUP_ROUND_1_SETTLEMENT, Phase.SETUP_ROUND_2_SETTLEMENT):
        out["settlement_vertices"] = game.legal_settlement_vertices(viewer_id, setup=True)
    elif game.phase in (Phase.SETUP_ROUND_1_ROAD, Phase.SETUP_ROUND_2_ROAD):
        out["road_edges"] = game.legal_road_edges(
            viewer_id, must_connect_vertex=game.setup_last_settlement_vertex
        )
        if game.config.is_seafarers:
            out["ship_edges"] = game.legal_ship_edges(
                viewer_id, must_connect_vertex=game.setup_last_settlement_vertex
            )
    elif game.phase == Phase.PRE_ROLL:
        out["can_roll"] = True
        if not game.dev_card_played_this_turn:
            out["playable_dev_cards"] = _playable_dev_cards(game, viewer_id)
    elif game.phase == Phase.ROBBER_MOVE:
        out["robber_tiles"] = game.legal_robber_tiles(viewer_id)
        if game.config.is_seafarers:
            out["pirate_tiles"] = game.legal_pirate_tiles(viewer_id)
    elif game.phase == Phase.ROBBER_STEAL:
        out["steal_targets"] = game.legal_steal_targets(viewer_id)
    elif game.phase == Phase.PLACE_HARBOR:
        out["harbor_placement_edges"] = game.legal_harbor_placement_edges(viewer_id)
    elif game.phase == Phase.ROAD_BUILDING:
        out["road_edges"] = game.legal_road_edges(viewer_id)
        if game.config.is_seafarers:
            out["ship_edges"] = game.legal_ship_edges(viewer_id)
    elif game.phase == Phase.MAIN:
        out["can_end_turn"] = True
        if game._can_afford(p, BUILD_COSTS["road"]):
            out["road_edges"] = game.legal_road_edges(viewer_id)
        if game.config.is_seafarers:
            if game._can_afford(p, BUILD_COSTS["ship"]):
                out["ship_edges"] = game.legal_ship_edges(viewer_id)
            out["movable_ship_edges"] = game.legal_movable_ships(viewer_id)
        if game._can_afford(p, BUILD_COSTS["settlement"]):
            out["settlement_vertices"] = game.legal_settlement_vertices(viewer_id, setup=False)
        if game._can_afford(p, BUILD_COSTS["city"]):
            out["city_vertices"] = game.legal_city_vertices(viewer_id)
        out["can_buy_dev_card"] = bool(game.dev_deck) and game._can_afford(p, BUILD_COSTS["dev_card"])
        if game.config.mode == "seafarers_pirates":
            out["can_attack_fortress"] = game.can_attack_fortress(viewer_id)
        if game.config.mode == "seafarers_wonders":
            out["buildable_wonders"] = game.legal_buildable_wonders(viewer_id)
        if not game.dev_card_played_this_turn:
            out["playable_dev_cards"] = _playable_dev_cards(game, viewer_id)

    return out


def _playable_dev_cards(game: CatanGame, player_id: str) -> List[str]:
    p = game.players[player_id]
    playable: List[str] = []
    seen = set()
    for card in p.dev_cards:
        if card == "victory_point" or card in seen:
            continue
        if card == "road_building":
            can_road = p.roads_left > 0 and bool(game.legal_road_edges(player_id))
            can_ship = (
                game.config.is_seafarers
                and p.ships_left > 0
                and bool(game.legal_ship_edges(player_id))
            )
            if not (can_road or can_ship):
                continue
        if card == "knight" and game.config.mode == "seafarers_pirates":
            if not any(owner == player_id and eid not in game.warships for eid, owner in game.ships.items()):
                continue
        if card == "year_of_plenty" and not game.config.infinite_bank and sum(game.bank.values()) == 0:
            continue
        seen.add(card)
        playable.append(card)
    return playable


def project_game_state(
    game: CatanGame,
    viewer_id: Optional[str],
    now: Optional[float] = None,
    include_board: bool = True,
) -> Dict[str, Any]:
    """Build a viewer-scoped JSON snapshot hiding opponents' private hands, dev cards, and fog decks."""
    now_ts = time.time() if now is None else now
    is_over = game.phase == Phase.GAME_OVER

    players_out: List[Dict[str, Any]] = []
    for pid in game.player_order:
        p = game.players[pid]
        pdata: Dict[str, Any] = {
            "player_id": pid,
            "name": p.name,
            "color": p.color,
            "hand_size": p.hand_size,
            "unplayed_dev_cards": p.total_unplayed_dev_cards,
            "knights_played": p.knights_played,
            "longest_road_length": p.longest_road_length,
            "public_vp": game.public_vp(pid),
            "roads_left": p.roads_left,
            "ships_left": p.ships_left,
            "settlements_left": p.settlements_left,
            "cities_left": p.cities_left,
            "starting_island_ids": sorted(p.starting_island_ids),
            "island_bonus_ids": sorted(p.island_bonus_ids),
            "bonus_vp": p.bonus_vp,
            "cloth": p.cloth,
            "conquered_fortress": p.conquered_fortress,
            "wonder_id": p.wonder_id,
            "wonder_level": p.wonder_level,
            "trade_muted_this_turn": p.trade_muted_this_turn,
            "ports": sorted(game.player_ports(pid)),
        }
        if pid == viewer_id:
            pdata["resources"] = dict(p.resources)
            pdata["dev_cards"] = list(p.dev_cards)
            pdata["new_dev_cards"] = list(p.new_dev_cards)
            pdata["hidden_vp_cards"] = p.hidden_vp_cards
            pdata["total_vp"] = game.total_vp(pid)
            pdata["bank_rates"] = {r: game.best_bank_rate(pid, r) for r in RESOURCES}
        elif is_over:
            pdata["hidden_vp_cards"] = p.hidden_vp_cards
            pdata["total_vp"] = game.total_vp(pid)
        players_out.append(pdata)

    offers_out: List[Dict[str, Any]] = []
    for offer in game.trade_offers.values():
        if offer.status in ("open", "completed"):
            offers_out.append(
                {
                    "offer_id": offer.offer_id,
                    "initiator_id": offer.initiator_id,
                    "give": dict(offer.give),
                    "want": dict(offer.want),
                    "target_id": offer.target_id,
                    "status": offer.status,
                    "expires_in_sec": max(0.0, round(offer.expires_at - now_ts, 1)),
                    "responses": dict(offer.responses),
                    "counter_offers": {
                        k: {"give": dict(v["give"]), "want": dict(v["want"])}
                        for k, v in offer.counter_offers.items()
                    },
                }
            )

    snapshot: Dict[str, Any] = {
        "phase": game.phase.value,
        "turn_number": game.turn_number,
        "current_player_id": game.current_player_id,
        "last_roll": list(game.last_roll) if game.last_roll else None,
        "robber_tile_id": game.robber_tile_id,
        "pirate_tile_id": game.pirate_tile_id,
        "active_raider": game.active_raider,
        "winner_id": game.winner_id,
        "config": {
            "mode": game.config.mode,
            "is_seafarers": game.config.is_seafarers,
            "victory_points": game.config.victory_points,
            "use_longest_road": game.config.use_longest_road,
            "use_largest_army": game.config.use_largest_army,
            "use_robber": game.config.use_robber,
            "board_type": game.config.board_type,
            "balanced_dice": game.config.balanced_dice,
            "friendly_robber": game.config.friendly_robber,
            "infinite_bank": game.config.infinite_bank,
            "discard_limit": game.config.discard_limit,
            "trade_timeout_sec": game.config.trade_timeout_sec,
            "max_offers_per_turn": game.config.max_offers_per_turn,
        },
        "buildings": {
            str(vid): {"player_id": owner, "type": btype}
            for vid, (owner, btype) in game.buildings.items()
        },
        "roads": {str(eid): owner for eid, owner in game.roads.items()},
        "ships": {str(eid): owner for eid, owner in game.ships.items()},
        "bank": dict(game.bank),
        "dev_deck_remaining": len(game.dev_deck),
        "longest_road": {
            "holder": game.longest_road_holder,
            "length": game.longest_road_length,
        },
        "largest_army": {
            "holder": game.largest_army_holder,
            "size": game.largest_army_size,
        },
        "pending_discards": dict(game.pending_discards),
        "pending_gold_picks": dict(game.pending_gold_picks),
        "pending_harbor_type": game.pending_harbor_type,
        "warships": sorted(game.warships),
        "fortresses": {str(k): dict(v) for k, v in game.board.pirate_fortresses.items()},
        "wonders": {
            wid: {
                "id": wid,
                "name": WONDERS_CATALOG[wid]["name"],
                "owner_id": game.wonders[wid]["owner_id"],
                "level": game.wonders[wid]["level"],
                "cost": dict(WONDERS_CATALOG[wid]["cost"]),
                "prereq": WONDERS_CATALOG[wid]["prereq"],
                "prereq_met_for_viewer": (
                    game.check_wonder_prereq(viewer_id, wid)
                    if viewer_id and viewer_id in game.players
                    else False
                ),
            }
            for wid in WONDERS_CATALOG
        } if game.config.mode == "seafarers_wonders" else {},
        "road_building_remaining": game.road_building_remaining,
        "offers_created_this_turn": game.offers_created_this_turn,
        "dev_card_played_this_turn": game.dev_card_played_this_turn,
        "players": players_out,
        "trade_offers": offers_out,
        "legal_actions": _legal_actions_for_viewer(game, viewer_id) if viewer_id else {},
        "final_scores": game.score_breakdown() if is_over else None,
        "stats": {
            "dice_counts": {str(k): int(v) for k, v in game.dice_counts.items()},
            "players": {pid: dict(st) for pid, st in game.player_stats.items()},
        },
        "event_seq": game._event_seq,
        "event_log": list(game.event_log[-50:]),
    }

    if include_board:
        snapshot["board"] = game.board.to_dict()

    return snapshot
